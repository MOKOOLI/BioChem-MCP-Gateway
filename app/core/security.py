"""Small security primitives shared by the API and tests."""
import hashlib
import hmac
import json
import re


_PDB_ID_PATTERN = re.compile(r"^[0-9][A-Za-z0-9]{3}$")


def api_key_matches(candidate: str | None, configured_key: str) -> bool:
    """Compare API keys without leaking comparison timing."""
    if not candidate or not configured_key:
        return False
    return hmac.compare_digest(candidate.encode("utf-8"), configured_key.encode("utf-8"))


def is_valid_pdb_id(value: str) -> bool:
    """Accept the four-character PDB accession format only."""
    return bool(_PDB_ID_PATTERN.fullmatch(value or ""))


def is_valid_exhaustiveness(value: int) -> bool:
    """Keep docking resource use within a documented bounded range."""
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 32
