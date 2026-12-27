"""Regression checks for the pure-stdlib wheel metadata."""

import tomllib
from email.parser import BytesParser
from pathlib import Path

from packages.common.pep660_backend import _metadata_bytes


def test_fallback_metadata_preserves_optional_dependencies():
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]
    metadata = BytesParser().parsebytes(_metadata_bytes(project))
    assert set(metadata.get_all("Provides-Extra")) == set(project["optional-dependencies"])
    for extra, dependencies in project["optional-dependencies"].items():
        for dependency in dependencies:
            requirement, separator, marker = dependency.partition(";")
            condition = f'extra == "{extra}"'
            if separator:
                condition = f"({marker.strip()}) and {condition}"
            assert f"{requirement.strip()}; {condition}" in metadata.get_all("Requires-Dist")
