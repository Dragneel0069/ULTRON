"""ULTRON Lab Engine: 6-Layer Self-Improvement, Optuna/Grid Experiments, Shadow & 12-State Registry."""

from ultron_lab_engine.experiments import ExperimentRunner
from ultron_lab_engine.models import (
    ApprovalAuditRecord,
    DiagnosisReport,
    ExperimentSummary,
    Hypothesis,
    SelfImprovementReport,
    ShadowEvaluationDTO,
    ShadowPositionDTO,
    StrategyVersionRecord,
    SubprocessRunnerConfig,
    TradeAttribution,
    TrialRecord,
    ValidationGateConfig,
)
from ultron_lab_engine.registry import StrategyRegistry, compute_config_sha256
from ultron_lab_engine.self_improvement import SelfImprovementEngine
from ultron_lab_engine.shadow import ShadowEvaluator

__all__ = [
    "ApprovalAuditRecord",
    "DiagnosisReport",
    "ExperimentRunner",
    "ExperimentSummary",
    "Hypothesis",
    "SelfImprovementEngine",
    "SelfImprovementReport",
    "ShadowEvaluationDTO",
    "ShadowEvaluator",
    "ShadowPositionDTO",
    "StrategyRegistry",
    "StrategyVersionRecord",
    "SubprocessRunnerConfig",
    "TradeAttribution",
    "TrialRecord",
    "ValidationGateConfig",
    "compute_config_sha256",
]
