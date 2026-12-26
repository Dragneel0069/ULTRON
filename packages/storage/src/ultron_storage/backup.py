"""Atomic SQLite .backup() and registry snapshot archive/restore with SHA-256 verification."""

import json
import shutil
import sqlite3
import zipfile
from dataclasses import dataclass
from pathlib import Path

from ultron_common.time_utils import now_utc
from ultron_security.integrity import compute_sha256, verify_sha256


@dataclass(frozen=True)
class BackupManifest:
    created_at_utc: str
    archive_path: str
    archive_sha256: str
    entries: dict[str, str]


def backup_sqlite_db(source_db: str | Path, dest_db: str | Path) -> Path:
    """Perform an atomic SQLite online backup via sqlite3.Connection.backup()."""
    src_path = Path(source_db)
    dst_path = Path(dest_db)
    if not src_path.exists():
        raise FileNotFoundError(f"Source SQLite database not found: {src_path}")
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dst_path.with_suffix(".tmp")

    src_conn = sqlite3.connect(str(src_path))
    dst_conn = sqlite3.connect(str(tmp_path))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    tmp_path.replace(dst_path)
    return dst_path


def restore_sqlite_db(backup_db: str | Path, target_db: str | Path) -> Path:
    """Atomically restore a SQLite backup file onto target_db."""
    return backup_sqlite_db(backup_db, target_db)


def create_ultron_snapshot(
    *,
    core_db: str | Path,
    lab_db: str | Path,
    registry_dir: str | Path,
    output_dir: str | Path,
    snapshot_name: str | None = None,
) -> BackupManifest:
    """Create a checksum-verified snapshot archive of Core DB, Lab DB, and Registry manifests."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = snapshot_name or now_utc().strftime("ultron-snapshot-%Y%m%dT%H%M%SZ")
    staging = out_dir / f".staging_{stamp}"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True, exist_ok=True)

    checksums: dict[str, str] = {}
    try:
        for label, db_path in (("core.db", Path(core_db)), ("lab.db", Path(lab_db))):
            if db_path.exists():
                staged_db = staging / label
                backup_sqlite_db(db_path, staged_db)
                checksums[label] = compute_sha256(staged_db)

        reg_path = Path(registry_dir)
        if reg_path.exists():
            for item in sorted(reg_path.rglob("*")):
                if item.is_file():
                    rel = Path("registry") / item.relative_to(reg_path)
                    dst = staging / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item, dst)
                    checksums[rel.as_posix()] = compute_sha256(dst)

        manifest_file = staging / "manifest.json"
        manifest_file.write_text(
            json.dumps(
                {
                    "created_at_utc": now_utc().isoformat(),
                    "entries": checksums,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        archive_path = out_dir / f"{stamp}.zip"
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for file_path in sorted(staging.rglob("*")):
                if file_path.is_file():
                    zf.write(file_path, arcname=file_path.relative_to(staging).as_posix())

        archive_sha = compute_sha256(archive_path)
        sha_sidecar = archive_path.with_suffix(".zip.sha256")
        sha_sidecar.write_text(f"{archive_sha}  {archive_path.name}\n", encoding="utf-8")
        return BackupManifest(
            created_at_utc=now_utc().isoformat(),
            archive_path=str(archive_path),
            archive_sha256=archive_sha,
            entries=checksums,
        )
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def verify_and_restore_snapshot(
    *,
    archive_path: str | Path,
    expected_sha256: str | None = None,
    core_db_target: str | Path,
    lab_db_target: str | Path,
    registry_dir_target: str | Path,
) -> dict[str, str]:
    """Verify SHA-256 checksums of a snapshot archive and restore Core DB, Lab DB, and Registry."""
    arc = Path(archive_path)
    if not arc.is_file():
        raise FileNotFoundError(f"Snapshot archive not found: {arc}")

    if expected_sha256 is None:
        sidecar = arc.with_suffix(".zip.sha256")
        if sidecar.is_file():
            expected_sha256 = sidecar.read_text(encoding="utf-8").strip().split()[0]

    if expected_sha256 is not None and not verify_sha256(arc, expected_sha256):
        raise ValueError(f"Snapshot archive SHA-256 mismatch for {arc}")

    extract_dir = arc.parent / f".restore_{arc.stem}"
    if extract_dir.exists():
        shutil.rmtree(extract_dir)
    extract_dir.mkdir(parents=True, exist_ok=True)
    try:
        extract_root = extract_dir.resolve()
        with zipfile.ZipFile(arc, "r") as zf:
            for member in zf.infolist():
                member_target = (extract_dir / member.filename).resolve()
                if not member_target.is_relative_to(extract_root):
                    raise ValueError(f"Unsafe snapshot archive member path: '{member.filename}'")
            zf.extractall(extract_dir)

        manifest_file = extract_dir / "manifest.json"
        if not manifest_file.is_file():
            raise ValueError("Snapshot archive missing manifest.json")
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        entries: dict[str, str] = manifest.get("entries", {})
        if not isinstance(entries, dict):
            raise ValueError("Snapshot manifest 'entries' must be a mapping")
        for rel_name, entry_sha in entries.items():
            entry_path = (extract_dir / rel_name).resolve()
            if not entry_path.is_relative_to(extract_root):
                raise ValueError(f"Snapshot manifest entry escapes extract directory: '{rel_name}'")
            if not verify_sha256(entry_path, entry_sha):
                raise ValueError(f"Checksum mismatch for snapshot entry '{rel_name}'")

        for db_name in ("core.db", "lab.db"):
            db_file = extract_dir / db_name
            if db_file.is_file() and db_name not in entries:
                raise ValueError(f"Snapshot archive '{db_name}' missing from manifest entries")

        reg_src = extract_dir / "registry"
        if reg_src.exists():
            for item in reg_src.rglob("*"):
                if item.is_file():
                    rel_key = (Path("registry") / item.relative_to(reg_src)).as_posix()
                    if rel_key not in entries:
                        raise ValueError(
                            f"Snapshot archive file '{rel_key}' missing from manifest entries"
                        )

        if (extract_dir / "core.db").is_file():
            restore_sqlite_db(extract_dir / "core.db", core_db_target)
        if (extract_dir / "lab.db").is_file():
            restore_sqlite_db(extract_dir / "lab.db", lab_db_target)

        reg_dst = Path(registry_dir_target)
        if reg_src.exists():
            reg_dst.mkdir(parents=True, exist_ok=True)
            for item in reg_src.rglob("*"):
                if item.is_file():
                    rel = item.relative_to(reg_src)
                    dst = reg_dst / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item, dst)
        return entries
    finally:
        if extract_dir.exists():
            shutil.rmtree(extract_dir, ignore_errors=True)
