"""Pure-stdlib PEP 517 / PEP 660 editable & wheel build backend for ULTRON.

Delegates to setuptools.build_meta if available, and falls back to a pure-stdlib
PEP 660 implementation so offline editable installs succeed without setuptools.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import tomllib
import zipfile
from pathlib import Path
from typing import Any

try:
    from setuptools import build_meta as _setuptools_meta
except ImportError:  # pragma: no cover - offline venv without setuptools
    _setuptools_meta = None


def _read_pyproject() -> dict[str, Any]:
    with Path("pyproject.toml").open("rb") as handle:
        return tomllib.load(handle)


def _normalize_dist_name(name: str) -> str:
    return name.replace("-", "_")


def _record_entry(arcname: str, data: bytes) -> tuple[str, str, str]:
    digest = hashlib.sha256(data).digest()
    b64 = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return arcname, f"sha256={b64}", str(len(data))


def _metadata_bytes(project: dict[str, Any]) -> bytes:
    lines = [
        "Metadata-Version: 2.1",
        f"Name: {project['name']}",
        f"Version: {project['version']}",
    ]
    if desc := project.get("description"):
        lines.append(f"Summary: {desc}")
    if req_py := project.get("requires-python"):
        lines.append(f"Requires-Python: {req_py}")
    for dep in project.get("dependencies", []):
        lines.append(f"Requires-Dist: {dep}")
    for extra, dependencies in project.get("optional-dependencies", {}).items():
        lines.append(f"Provides-Extra: {extra}")
        for dependency in dependencies:
            requirement, separator, marker = dependency.partition(";")
            condition = f'extra == "{extra}"'
            if separator:
                condition = f"({marker.strip()}) and {condition}"
            lines.append(f"Requires-Dist: {requirement.strip()}; {condition}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def _wheel_bytes() -> bytes:
    return (
        b"Wheel-Version: 1.0\n"
        b"Generator: ultron-pep660\n"
        b"Root-Is-Purelib: true\n"
        b"Tag: py3-none-any\n"
    )


def _entry_points_bytes(project: dict[str, Any]) -> bytes | None:
    scripts = project.get("scripts") or {}
    if not scripts:
        return None
    lines = ["[console_scripts]"]
    for cmd, target in scripts.items():
        lines.append(f"{cmd} = {target}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def _editable_pth_bytes(pyproject: dict[str, Any]) -> bytes:
    root = Path.cwd().resolve()
    paths: list[str] = []
    pkg_dir = pyproject.get("tool", {}).get("setuptools", {}).get("package-dir", {})
    seen: set[str] = set()
    for _pkg, rel in pkg_dir.items():
        parent = (root / rel).resolve().parent if rel != "." else root
        s = str(parent)
        if s not in seen:
            seen.add(s)
            paths.append(s)
    if str(root) not in seen:
        paths.append(str(root))
    return ("\n".join(paths) + "\n").encode("utf-8")


def get_requires_for_build_editable(config_settings: dict[str, Any] | None = None) -> list[str]:
    if _setuptools_meta is not None:
        return list(_setuptools_meta.get_requires_for_build_editable(config_settings))
    return []


def get_requires_for_build_wheel(config_settings: dict[str, Any] | None = None) -> list[str]:
    if _setuptools_meta is not None:
        return list(_setuptools_meta.get_requires_for_build_wheel(config_settings))
    return []


def build_editable(
    wheel_directory: str,
    config_settings: dict[str, Any] | None = None,
    metadata_directory: str | None = None,
) -> str:
    if _setuptools_meta is not None:
        return str(
            _setuptools_meta.build_editable(wheel_directory, config_settings, metadata_directory)
        )

    pyproject = _read_pyproject()
    project = pyproject["project"]
    dist_name = _normalize_dist_name(project["name"])
    version = str(project["version"])
    wheel_filename = f"{dist_name}-{version}-0.editable-py3-none-any.whl"
    wheel_path = Path(wheel_directory) / wheel_filename
    dist_info = f"{dist_name}-{version}.dist-info"

    files: dict[str, bytes] = {
        f"{dist_name}.pth": _editable_pth_bytes(pyproject),
        f"{dist_info}/METADATA": _metadata_bytes(project),
        f"{dist_info}/WHEEL": _wheel_bytes(),
    }
    ep = _entry_points_bytes(project)
    if ep is not None:
        files[f"{dist_info}/entry_points.txt"] = ep

    rec_buf = io.StringIO()
    writer = csv.writer(rec_buf, lineterminator="\n")
    for arcname, data in files.items():
        writer.writerow(_record_entry(arcname, data))
    writer.writerow((f"{dist_info}/RECORD", "", ""))
    files[f"{dist_info}/RECORD"] = rec_buf.getvalue().encode("utf-8")

    with zipfile.ZipFile(wheel_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname, data in files.items():
            zf.writestr(arcname, data)
    return wheel_filename


def build_wheel(
    wheel_directory: str,
    config_settings: dict[str, Any] | None = None,
    metadata_directory: str | None = None,
) -> str:
    if _setuptools_meta is not None:
        return str(
            _setuptools_meta.build_wheel(wheel_directory, config_settings, metadata_directory)
        )
    # Minimal purelib wheel fallback
    pyproject = _read_pyproject()
    project = pyproject["project"]
    dist_name = _normalize_dist_name(project["name"])
    version = str(project["version"])
    wheel_filename = f"{dist_name}-{version}-py3-none-any.whl"
    wheel_path = Path(wheel_directory) / wheel_filename
    dist_info = f"{dist_name}-{version}.dist-info"

    files: dict[str, bytes] = {
        f"{dist_info}/METADATA": _metadata_bytes(project),
        f"{dist_info}/WHEEL": _wheel_bytes(),
    }
    ep = _entry_points_bytes(project)
    if ep is not None:
        files[f"{dist_info}/entry_points.txt"] = ep

    pkg_dir = pyproject.get("tool", {}).get("setuptools", {}).get("package-dir", {})
    for pkg_name, rel_path in pkg_dir.items():
        if not pkg_name:
            continue
        src_dir = Path(rel_path)
        if src_dir.is_dir():
            for py_file in src_dir.rglob("*.py"):
                arc = (Path(pkg_name) / py_file.relative_to(src_dir)).as_posix()
                files[arc] = py_file.read_bytes()

    rec_buf = io.StringIO()
    writer = csv.writer(rec_buf, lineterminator="\n")
    for arcname, data in files.items():
        writer.writerow(_record_entry(arcname, data))
    writer.writerow((f"{dist_info}/RECORD", "", ""))
    files[f"{dist_info}/RECORD"] = rec_buf.getvalue().encode("utf-8")

    with zipfile.ZipFile(wheel_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname, data in files.items():
            zf.writestr(arcname, data)
    return wheel_filename
