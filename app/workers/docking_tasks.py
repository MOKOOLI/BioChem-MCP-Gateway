import subprocess
import tempfile
import time
from datetime import datetime, timezone

import redis
from pathlib import Path

import httpx
from loguru import logger

from app.core.config import settings
from app.core.security import (
    is_valid_exhaustiveness,
    is_valid_pdb_id,
    tenant_active_jobs_key,
    tenant_daily_metrics_key,
)
from app.workers.celery_app import celery_app


MAX_RECEPTOR_BYTES = 100 * 1024 * 1024
MAX_SMILES_LENGTH = 4096
MAX_DOCKING_HEAVY_ATOMS = 200
PREPARATION_TIMEOUT_SECONDS = 120
VINA_TIMEOUT_SECONDS = 540


@celery_app.task(bind=True, name="dock_ligand")
def dock_ligand_task(self, smiles: str, pdb_id: str, exhaustiveness: int = 8, tenant_id: str = "_legacy_shared", usage_day: str | None = None) -> dict:
    """Run a bounded docking task against a validated PDB accession."""

    started_at = time.monotonic()
    task_outcome = "failed"
    try:
        if not is_valid_pdb_id(pdb_id):
            return {"status": "error", "error": "Invalid PDB accession"}
        if not is_valid_exhaustiveness(exhaustiveness):
            return {"status": "error", "error": "Exhaustiveness must be between 1 and 32"}
        if not smiles or len(smiles) > MAX_SMILES_LENGTH:
            return {"status": "error", "error": "SMILES input is empty or too long"}
    
        pdb_id = pdb_id.lower()
        self.update_state(state="PROGRESS", meta={"step": "start"})
        logger.info("Starting docking for PDB accession {}", pdb_id)
    
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                receptor_cif = tmp_path / f"{pdb_id}.cif"
                receptor_pdb = tmp_path / f"{pdb_id}.pdb"
                cleaned_pdb = tmp_path / "cleaned.pdb"
                ligand_pdbqt = tmp_path / "ligand.pdbqt"
                receptor_basename = tmp_path / "receptor"
                receptor_pdbqt = tmp_path / "receptor.pdbqt"
                box_txt = tmp_path / "receptor.box.txt"
                out_pdbqt = tmp_path / "out.pdbqt"
    
                self.update_state(state="PROGRESS", meta={"step": "download_receptor"})
                cif_url = f"https://www.ebi.ac.uk/pdbe/static/entry/{pdb_id}_updated.cif"
                with httpx.stream("GET", cif_url, timeout=60) as response:
                    response.raise_for_status()
                    content_length = response.headers.get("content-length")
                    if content_length is not None:
                        if not content_length.isascii() or not content_length.isdigit():
                            raise ValueError("Receptor structure Content-Length header is malformed")
                        if int(content_length) > MAX_RECEPTOR_BYTES:
                            raise ValueError("Receptor structure exceeds the configured download limit")
                    downloaded_bytes = 0
                    with open(receptor_cif, "wb") as file_obj:
                        for chunk in response.iter_bytes():
                            downloaded_bytes += len(chunk)
                            if downloaded_bytes > MAX_RECEPTOR_BYTES:
                                raise ValueError("Receptor structure exceeds the configured download limit")
                            file_obj.write(chunk)
                    if downloaded_bytes == 0:
                        raise ValueError("Receptor structure download was empty")
    
                self.update_state(state="PROGRESS", meta={"step": "convert_receptor"})
                subprocess.run(
                    ["obabel", str(receptor_cif), "-O", str(receptor_pdb), "-h"],
                    check=True,
                    capture_output=True,
                    timeout=PREPARATION_TIMEOUT_SECONDS,
                )
    
                self.update_state(state="PROGRESS", meta={"step": "clean_receptor"})
                with open(receptor_pdb, "r") as source, open(cleaned_pdb, "w") as target:
                    for line in source:
                        if line.startswith(("ATOM", "HETATM")) and len(line) > 21:
                            if line[21] == "A" and line[17:20].strip() not in ("HOH", "WAT"):
                                target.write(line)
    
                self.update_state(state="PROGRESS", meta={"step": "prepare_ligand"})
                from rdkit import Chem
                from rdkit.Chem import AllChem
                from meeko import MoleculePreparation, PDBQTWriterLegacy

                mol = Chem.MolFromSmiles(smiles)
                if mol is None:
                    return {"status": "error", "error": "Invalid or unsupported SMILES input"}
                if mol.GetNumHeavyAtoms() > MAX_DOCKING_HEAVY_ATOMS:
                    return {
                        "status": "error",
                        "error": f"Molecule exceeds the {MAX_DOCKING_HEAVY_ATOMS}-heavy-atom docking limit",
                    }
    
                mol = Chem.AddHs(mol)
                if AllChem.EmbedMolecule(mol, randomSeed=42) != 0:
                    return {"status": "error", "error": "Failed to embed 3D coordinates"}
                AllChem.MMFFOptimizeMolecule(mol)
    
                preparator = MoleculePreparation()
                mol_setups = preparator.prepare(mol)
                if not mol_setups:
                    return {"status": "error", "error": "Molecule preparation failed"}
    
                pdbqt_result = PDBQTWriterLegacy.write_string(mol_setups[0])
                pdbqt_string = pdbqt_result[0] if isinstance(pdbqt_result, tuple) else pdbqt_result
                with open(ligand_pdbqt, "w") as file_obj:
                    file_obj.write(pdbqt_string)
    
                self.update_state(state="PROGRESS", meta={"step": "prepare_receptor"})
                subprocess.run(
                    [
                        "mk_prepare_receptor.py",
                        "-i", str(cleaned_pdb),
                        "-o", str(receptor_basename),
                        "-p", "-v",
                        "--box_size", "22", "22", "22",
                        "--box_center", "0", "0", "0",
                        "-a",
                        "--delete_residues", "HOH",
                    ],
                    check=True,
                    capture_output=True,
                    timeout=PREPARATION_TIMEOUT_SECONDS,
                )
    
                if not box_txt.exists():
                    box_txt.write_text(
                        "center_x = 0\ncenter_y = 0\ncenter_z = 0\n"
                        "size_x = 22\nsize_y = 22\nsize_z = 22\n",
                        encoding="utf-8",
                    )
    
                self.update_state(state="PROGRESS", meta={"step": "vina"})
                result = subprocess.run(
                    [
                        "vina",
                        "--receptor", str(receptor_pdbqt),
                        "--ligand", str(ligand_pdbqt),
                        "--config", str(box_txt),
                        "--out", str(out_pdbqt),
                        "--exhaustiveness", str(exhaustiveness),
                        "--num_modes", "10",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=VINA_TIMEOUT_SECONDS,
                )
    
                if result.returncode != 0:
                    logger.error("Docking engine returned a non-zero exit code")
                    return {"status": "error", "error": "Docking engine failed; inspect authorized server logs"}
    
                energies = []
                for line in result.stdout.splitlines():
                    parts = line.strip().split()
                    if len(parts) >= 2 and parts[0].isdigit():
                        try:
                            energies.append(float(parts[1]))
                        except ValueError:
                            continue
    
                self.update_state(state="PROGRESS", meta={"step": "done"})
                task_outcome = "completed"
                return {
                    "status": "ok",
                    "pdb_id": pdb_id,
                    "smiles": smiles,
                    "num_poses": len(energies),
                    "energies": energies,
                    "best_energy": min(energies) if energies else None,
                }
    
        except subprocess.TimeoutExpired:
            logger.warning("Docking subprocess exceeded its execution time limit")
            return {"status": "error", "error": "Docking execution timed out"}
        except subprocess.CalledProcessError:
            logger.exception("Docking failed during a subprocess step")
            return {"status": "error", "error": "Docking preparation failed"}
        except Exception:
            logger.exception("Docking task failed unexpectedly")
            return {"status": "error", "error": "Docking task failed unexpectedly"}
    finally:
        elapsed_seconds = max(1, int(time.monotonic() - started_at + 0.999))
        metrics_period = usage_day or datetime.now(timezone.utc).date().isoformat()
        metrics_key = tenant_daily_metrics_key(tenant_id, metrics_period)
        client = None
        try:
            client = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)
            client.hincrby(metrics_key, "compute_seconds", elapsed_seconds)
            client.hincrby(metrics_key, "completed_jobs" if task_outcome == "completed" else "failed_jobs", 1)
            client.expire(metrics_key, 90 * 24 * 60 * 60)
            client.zrem(tenant_active_jobs_key(tenant_id), self.request.id)
        except Exception:
            logger.exception("Could not persist tenant compute usage or release concurrency slot")
        finally:
            if client is not None:
                client.close()
