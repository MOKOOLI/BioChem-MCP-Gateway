from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.cheminformatics.rdkit_service import RDKitService

router = APIRouter(prefix="/api/molecules", tags=["molecules"])


class AnalyzeRequest(BaseModel):
    smiles: str = Field(min_length=1, max_length=4096)


class SimilarityRequest(BaseModel):
    smiles_a: str = Field(min_length=1, max_length=4096)
    smiles_b: str = Field(min_length=1, max_length=4096)


@router.post("/analyze")
async def analyze_molecule(req: AnalyzeRequest):
    canonical = RDKitService.to_canonical_smiles(req.smiles)
    if canonical is None:
        raise HTTPException(400, "Invalid or unsupported SMILES input")
    dl = RDKitService.compute_drug_likeness(req.smiles)
    return {
        "input_smiles": req.smiles,
        "canonical_smiles": canonical,
        "drug_likeness": RDKitService.to_dict(dl) if dl else None,
    }


@router.post("/similarity")
async def similarity(req: SimilarityRequest):
    if not RDKitService.to_canonical_smiles(req.smiles_a) or not RDKitService.to_canonical_smiles(req.smiles_b):
        raise HTTPException(400, "Both inputs must be valid SMILES strings")
    return {"smiles_a": req.smiles_a, "smiles_b": req.smiles_b,
            "tanimoto": RDKitService.similarity(req.smiles_a, req.smiles_b)}
