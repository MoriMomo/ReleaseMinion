"""ReleaseMinion: Release Readiness and Docs-Drift Assistant."""

from .collectors import RefFacts, collect_ref_facts
from .config import CollectorScopeConfig, ReleaseMinionConfig
from .delta import DriftReport, Finding, compute_drift

__version__ = "0.1.0"

# Note: `assess_readiness` / `ReadinessVerdict` live in releaseminion.agent and are
# imported from there on demand; they are not re-exported here so that importing
# this package never pulls in the openminion runtime.

__all__ = [
    "CollectorScopeConfig",
    "DriftReport",
    "Finding",
    "RefFacts",
    "ReleaseMinionConfig",
    "__version__",
    "collect_ref_facts",
    "compute_drift",
]
