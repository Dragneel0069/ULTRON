"""SHA-256 checksum computation and backup/manifest integrity verification."""

import hashlib
import hmac
from pathlib import Path


def compute_sha256(path: str | Path) -> str:
    """Compute hexadecimal SHA-256 digest of a file using 64 KiB streaming reads."""
    file_path = Path(path)
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        while chunk := handle.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def verify_sha256(path: str | Path, expected_hex: str) -> bool:
    """Verify file SHA-256 checksum using constant-time comparison."""
    file_path = Path(path)
    if not file_path.is_file():
        return False
    actual = compute_sha256(file_path)
    return hmac.compare_digest(actual.lower(), expected_hex.strip().lower())
