"""Static AST architectural import boundary & strata-trading/brand exclusion tests."""

from __future__ import annotations

import ast
import sys
from dataclasses import dataclass
from pathlib import Path

from tests.conftest import ULTRON_ROOT, assert_ultron_imports_in_workspace

STDLIB_MODULES: frozenset[str] = frozenset(sys.stdlib_module_names) | {"__future__"}

COMMON_ALLOWED_THIRD_PARTY: frozenset[str] = frozenset(
    {"pydantic", "pydantic_settings", "yaml", "tzdata"}
)
UNIVERSE_ALLOWED_THIRD_PARTY: frozenset[str] = frozenset({"pydantic"})

LLM_SDK_MODULES: frozenset[str] = frozenset(
    {"openai", "anthropic", "google", "langgraph", "langchain", "litellm"}
)
LIVE_ADAPTER_MARKERS: tuple[str, ...] = (
    "ultron_execution.adapters",
    "ultron_execution.mt5_bridge",
    "packages.execution.adapters",
    "packages.execution.mt5_bridge",
    "MT5BrokerAdapter",
    "OandaBrokerAdapter",
)

EXCLUDED_BRAND_AND_STRATA_TOKENS: tuple[str, ...] = (
    "nifty_paper",
    "zerodha",
    "kite_",
    "vantage_",
    "elefin",
    "jarvis",
    "strata-trading",
    "strata_trading",
    "kraken-xau",
    "crypto-exchanges",
)

SCANNABLE_TEXT_SUFFIXES: frozenset[str] = frozenset(
    {
        ".py",
        ".yaml",
        ".yml",
        ".json",
        ".toml",
        ".ini",
        ".ps1",
        ".sh",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".html",
        ".css",
        ".md",
    }
)


@dataclass(frozen=True)
class ImportRef:
    file_path: Path
    lineno: int
    module: str
    names: tuple[str, ...]

    @property
    def top_level(self) -> str:
        return self.module.split(".")[0]


def _iter_python_files(rel_dir: str) -> list[Path]:
    target = ULTRON_ROOT / rel_dir
    if not target.exists():
        return []
    return sorted(
        p
        for p in target.rglob("*.py")
        if "__pycache__" not in p.parts and ".venv" not in p.parts
    )


def _extract_imports(file_path: Path, package_root_name: str | None = None) -> list[ImportRef]:
    source = file_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(file_path))
    refs: list[ImportRef] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                refs.append(
                    ImportRef(
                        file_path=file_path,
                        lineno=node.lineno,
                        module=alias.name,
                        names=(alias.asname or alias.name,),
                    )
                )
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level > 0 and package_root_name:
                mod = f"{package_root_name}.{mod}".rstrip(".")
            imported_names = tuple(alias.name for alias in node.names)
            refs.append(
                ImportRef(
                    file_path=file_path,
                    lineno=node.lineno,
                    module=mod,
                    names=imported_names,
                )
            )
    return refs


def _check_forbidden_markers(
    files: list[Path],
    *,
    forbidden_modules: tuple[str, ...] = (),
    forbidden_names: tuple[str, ...] = (),
    package_root_name: str | None = None,
) -> list[str]:
    violations: list[str] = []
    for py_file in files:
        for ref in _extract_imports(py_file, package_root_name=package_root_name):
            for mod_prefix in forbidden_modules:
                if ref.module == mod_prefix or ref.module.startswith(f"{mod_prefix}."):
                    violations.append(
                        f"{py_file.relative_to(ULTRON_ROOT)}:{ref.lineno} imports forbidden '{ref.module}'"
                    )
            for name in ref.names:
                full_ref = f"{ref.module}.{name}" if ref.module else name
                if name in forbidden_names or any(
                    full_ref == m or full_ref.startswith(f"{m}.") for m in forbidden_modules
                ):
                    violations.append(
                        f"{py_file.relative_to(ULTRON_ROOT)}:{ref.lineno} imports forbidden symbol '{full_ref}'"
                    )
    return violations


def test_ultron_packages_resolve_in_workspace() -> None:
    """All imported ultron_* modules must resolve under F:\\jk_Ultron, never C:\\Users\\lenovo\\ULTRON."""
    assert_ultron_imports_in_workspace()


def test_boundary_rule_1_common_dependencies() -> None:
    """Rule 1: packages/common imports ONLY stdlib + pydantic/pyyaml/tzdata + ultron_common."""
    files = _iter_python_files("packages/common/src")
    assert files, "packages/common/src must exist and contain source files"

    allowed = STDLIB_MODULES | COMMON_ALLOWED_THIRD_PARTY | {"ultron_common"}
    violations: list[str] = []
    for py_file in files:
        for ref in _extract_imports(py_file, package_root_name="ultron_common"):
            if ref.top_level not in allowed:
                violations.append(
                    f"{py_file.relative_to(ULTRON_ROOT)}:{ref.lineno} imports disallowed '{ref.module}'"
                )
    assert not violations, "Rule 1 violation(s):\n" + "\n".join(violations)


def test_boundary_rule_2_universe_dependencies() -> None:
    """Rule 2: packages/universe imports ONLY stdlib + pydantic + ultron_common + ultron_universe."""
    files = _iter_python_files("packages/universe/src")
    assert files, "packages/universe/src must exist and contain source files"

    allowed = STDLIB_MODULES | UNIVERSE_ALLOWED_THIRD_PARTY | {"ultron_common", "ultron_universe"}
    violations: list[str] = []
    for py_file in files:
        for ref in _extract_imports(py_file, package_root_name="ultron_universe"):
            if ref.top_level not in allowed:
                violations.append(
                    f"{py_file.relative_to(ULTRON_ROOT)}:{ref.lineno} imports disallowed '{ref.module}'"
                )
    assert not violations, "Rule 2 violation(s):\n" + "\n".join(violations)


def test_boundary_rule_3_core_foundation_never_imports_execution_or_apps() -> None:
    """Rule 3: market_data, intelligence, storage, observability, security never import execution/core/lab."""
    for pkg in ("storage", "observability", "security"):
        assert _iter_python_files(f"packages/{pkg}/src"), f"packages/{pkg}/src must exist"

    target_dirs = (
        "packages/market_data",
        "packages/intelligence",
        "packages/storage",
        "packages/observability",
        "packages/security",
    )
    forbidden = (
        "ultron_execution",
        "packages.execution",
        "ultron_core",
        "apps.core",
        "ultron_lab",
        "apps.lab",
    )
    violations: list[str] = []
    for rel_dir in target_dirs:
        files = _iter_python_files(rel_dir)
        violations.extend(_check_forbidden_markers(files, forbidden_modules=forbidden))
    assert not violations, "Rule 3 violation(s):\n" + "\n".join(violations)


def test_boundary_rule_4_ai_never_imports_execution_or_brokers() -> None:
    """Rule 4: packages/ai never imports execution or live broker adapters."""
    files = _iter_python_files("packages/ai")
    violations = _check_forbidden_markers(
        files,
        forbidden_modules=("ultron_execution", "packages.execution", *LIVE_ADAPTER_MARKERS),
        forbidden_names=("MT5BrokerAdapter", "OandaBrokerAdapter"),
        package_root_name="ultron_ai",
    )
    assert not violations, "Rule 4 violation(s):\n" + "\n".join(violations)


def test_boundary_rule_5_risk_isolated_from_ai_and_execution() -> None:
    """Rule 5: packages/risk imports only common/universe/storage/observability among ultron_* and never AI/LLMs."""
    files = _iter_python_files("packages/risk")
    allowed_ultron = {
        "ultron_common",
        "ultron_universe",
        "ultron_storage",
        "ultron_observability",
        "ultron_risk",
    }
    violations: list[str] = []
    for py_file in files:
        for ref in _extract_imports(py_file, package_root_name="ultron_risk"):
            top = ref.top_level
            if top.startswith("ultron_") and top not in allowed_ultron:
                violations.append(
                    f"{py_file.relative_to(ULTRON_ROOT)}:{ref.lineno} imports forbidden '{ref.module}'"
                )
            if top in LLM_SDK_MODULES or top in {"packages", "apps"}:
                violations.append(
                    f"{py_file.relative_to(ULTRON_ROOT)}:{ref.lineno} imports forbidden '{ref.module}'"
                )
    assert not violations, "Rule 5 violation(s):\n" + "\n".join(violations)


def test_boundary_rule_6_strategies_never_import_execution() -> None:
    """Rule 6: packages/strategies never imports packages/execution or live broker adapters."""
    files = _iter_python_files("packages/strategies")
    violations = _check_forbidden_markers(
        files,
        forbidden_modules=("ultron_execution", "packages.execution", *LIVE_ADAPTER_MARKERS),
        forbidden_names=("MT5BrokerAdapter", "OandaBrokerAdapter"),
        package_root_name="ultron_strategies",
    )
    assert not violations, "Rule 6 violation(s):\n" + "\n".join(violations)


def test_boundary_rule_7_live_adapters_isolated_from_init_and_lab() -> None:
    """Rule 7: execution/__init__.py never re-exports live adapters; backtest & lab_engine never import them or core."""
    exec_init = ULTRON_ROOT / "packages/execution/src/ultron_execution/__init__.py"
    violations: list[str] = []
    if exec_init.exists():
        violations.extend(
            _check_forbidden_markers(
                [exec_init],
                forbidden_modules=(
                    "ultron_execution.adapters",
                    "ultron_execution.mt5_bridge",
                    "adapters",
                    "mt5_bridge",
                ),
                forbidden_names=("MT5BrokerAdapter", "OandaBrokerAdapter", "adapters", "mt5_bridge"),
                package_root_name="ultron_execution",
            )
        )
        tree = ast.parse(exec_init.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and node.value in {"MT5BrokerAdapter", "OandaBrokerAdapter", "adapters", "mt5_bridge"}
            ):
                violations.append(
                    f"{exec_init.relative_to(ULTRON_ROOT)}:{node.lineno} exports forbidden '{node.value}'"
                )

    for rel_dir in ("packages/backtest", "packages/lab_engine"):
        files = _iter_python_files(rel_dir)
        violations.extend(
            _check_forbidden_markers(
                files,
                forbidden_modules=(
                    "ultron_execution.adapters",
                    "ultron_execution.mt5_bridge",
                    "packages.execution.adapters",
                    "packages.execution.mt5_bridge",
                    "ultron_core",
                    "apps.core",
                ),
                forbidden_names=("MT5BrokerAdapter", "OandaBrokerAdapter"),
            )
        )
    assert not violations, "Rule 7 violation(s):\n" + "\n".join(violations)


def test_boundary_rule_8_core_and_lab_mutual_isolation() -> None:
    """Rule 8: apps/lab never imports apps/core or live adapters; apps/core never imports lab_engine or apps/lab."""
    lab_files = _iter_python_files("apps/lab")
    core_files = _iter_python_files("apps/core")
    violations: list[str] = []

    violations.extend(
        _check_forbidden_markers(
            lab_files,
            forbidden_modules=(
                "ultron_core",
                "apps.core",
                "ultron_execution.adapters",
                "ultron_execution.mt5_bridge",
                "packages.execution.adapters",
                "packages.execution.mt5_bridge",
            ),
            forbidden_names=("MT5BrokerAdapter", "OandaBrokerAdapter"),
            package_root_name="ultron_lab",
        )
    )
    violations.extend(
        _check_forbidden_markers(
            core_files,
            forbidden_modules=("ultron_lab_engine", "packages.lab_engine", "ultron_lab", "apps.lab"),
            package_root_name="ultron_core",
        )
    )
    assert not violations, "Rule 8 violation(s):\n" + "\n".join(violations)


def test_boundary_rule_9_api_never_imports_live_adapters() -> None:
    """Rule 9: apps/api never imports live broker adapters directly."""
    api_files = _iter_python_files("apps/api")
    violations = _check_forbidden_markers(
        api_files,
        forbidden_modules=(
            "ultron_execution.adapters",
            "ultron_execution.mt5_bridge",
            "packages.execution.adapters",
            "packages.execution.mt5_bridge",
        ),
        forbidden_names=("MT5BrokerAdapter", "OandaBrokerAdapter"),
        package_root_name="ultron_api",
    )
    assert not violations, "Rule 9 violation(s):\n" + "\n".join(violations)


def test_boundary_rule_10_brand_and_strata_exclusion_scan() -> None:
    """Rule 10: Zero excluded legacy brand or strata-trading identifiers in runtime/config/migration/script paths."""
    scan_roots = ("packages", "apps", "configs", "migrations", "scripts")
    exempt_parts = ("node_modules", ".venv", "__pycache__", "dist", ".vite")
    hits: list[str] = []

    for root_name in scan_roots:
        base = ULTRON_ROOT / root_name
        if not base.exists():
            continue
        for file_path in sorted(base.rglob("*")):
            if not file_path.is_file():
                continue
            if any(part in exempt_parts for part in file_path.parts):
                continue
            if file_path.suffix.lower() not in SCANNABLE_TEXT_SUFFIXES:
                continue
            rel = file_path.relative_to(ULTRON_ROOT).as_posix()
            if rel == "docs/REPOSITORY_AUDIT.md" or rel.startswith("tests/boundary/"):
                continue

            content_lower = file_path.read_text(encoding="utf-8", errors="ignore").lower()
            for token in EXCLUDED_BRAND_AND_STRATA_TOKENS:
                if token in content_lower:
                    hits.append(f"{rel}: contains excluded token '{token}'")

    assert not hits, "Exclusion scan failed:\n" + "\n".join(hits)
