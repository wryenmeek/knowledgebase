"""Shared, spec-aligned contracts for knowledgebase tooling CLIs."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
import fnmatch
import json
from typing import Any


class PolicyId(StrEnum):
    """Canonical policy identifiers from SPEC.md."""

    AUTO_PERSIST_WHEN_HIGH_VALUE = "auto_persist_when_high_value"
    CONTINUE_AND_REPORT_PER_SOURCE = "continue_and_report_per_source"
    LOG_ONLY_STATE_CHANGES = "log_only_state_changes"
    EXTERNAL_ASSETS_ALLOWED_AS_AUTHORITATIVE_IF_CHECKSUMED = (
        "external_assets_allowed_as_authoritative_if_checksumed"
    )
    CUSTOM_PER_WORKFLOW_MATRIX = "custom_per_workflow_matrix"
    WORKFLOW_CONCURRENCY_GROUP_PLUS_LOCAL_FILE_LOCK = (
        "workflow_concurrency_group_plus_local_file_lock"
    )


POLICY_IDENTIFIERS: tuple[str, ...] = tuple(policy.value for policy in PolicyId)


class TokenProfileId(StrEnum):
    """Canonical CI token profile identifiers from SPEC.md.

    Declaration order matches CI workflow numbering (CI-1..CI-N).
    tests/kb/test_contracts.py asserts the positional tuple — maintain CI order
    when adding new profiles.
    """

    GATEKEEPER = "tp-gatekeeper"
    ANALYST_READONLY = "tp-analyst-readonly"
    PR_PRODUCER = "tp-pr-producer"
    FRAMEWORK_WRITER = "tp-framework-writer"
    GITHUB_MONITOR = "tp-github-monitor"
    FRESHNESS_READONLY = "tp-freshness-readonly"
    CUSTOMIZATIONS_READWRITE = "tp-customizations-readwrite"
    DRIVE_MONITOR = "tp-drive-monitor"


TOKEN_PROFILE_IDS: tuple[str, ...] = tuple(profile.value for profile in TokenProfileId)


WRITE_ALLOWLIST_PATHS: tuple[str, ...] = (
    "wiki/**",
    "wiki/index.md",
    "wiki/log.md",
    "raw/processed/**",
    "raw/rejected/**",
)

# Write allowlist for the CI-5 GitHub source monitor workflow (ADR-012).
# CI-5 writes to raw/assets/ and raw/github-sources/ in addition to wiki/.
GITHUB_MONITOR_WRITE_ALLOWLIST_PATHS: tuple[str, ...] = (
    "raw/assets/**",
    "raw/github-sources/**",
    "wiki/**",
)

# Write allowlist for the CI-6 Google Drive source monitor workflow (ADR-021).
# CI-6 writes to raw/assets/gdrive/, raw/drive-sources/, and wiki/.
DRIVE_MONITOR_WRITE_ALLOWLIST_PATHS: tuple[str, ...] = (
    "raw/assets/gdrive/**",
    "raw/drive-sources/**",
    "wiki/**",
)
WRITE_LOCK_PATH = "wiki/.kb_write.lock"
GITHUB_SOURCES_LOCK_PATH = "raw/.github-sources.lock"
REJECTION_REGISTRY_LOCK_PATH = "raw/.rejection-registry.lock"
DRIVE_SOURCES_LOCK_PATH = "raw/.drive-sources.lock"
CHECKPOINT_REGISTRY_LOCK_PATH = "raw/.wiki-processing-checkpoint.lock"
# ADR-028 — instruction-locality ladder; sibling pattern per ADR-005 / ADR-013.
CUSTOMIZATIONS_LOCK_PATH = ".github/.customizations.lock"
GOVERNANCE_META_LOCK_PATH = "raw/.governance-meta.lock"
GOVERNANCE_SIBLING_LOCKS: frozenset[str] = frozenset(
    {
        WRITE_LOCK_PATH,
        REJECTION_REGISTRY_LOCK_PATH,
        CUSTOMIZATIONS_LOCK_PATH,
        GITHUB_SOURCES_LOCK_PATH,
        DRIVE_SOURCES_LOCK_PATH,
        CHECKPOINT_REGISTRY_LOCK_PATH,
    }
)

# Exact basenames of all governance lock files. Derived from the path constants
# above so that this frozenset stays in sync automatically (ADR-011: single
# source of truth — do NOT hardcode lock basenames independently).
import os as _os
GOVERNANCE_LOCK_FILES: frozenset[str] = frozenset({
    _os.path.basename(WRITE_LOCK_PATH),
    _os.path.basename(GITHUB_SOURCES_LOCK_PATH),
    _os.path.basename(REJECTION_REGISTRY_LOCK_PATH),
    _os.path.basename(DRIVE_SOURCES_LOCK_PATH),
    _os.path.basename(CHECKPOINT_REGISTRY_LOCK_PATH),
    _os.path.basename(CUSTOMIZATIONS_LOCK_PATH),
    _os.path.basename(GOVERNANCE_META_LOCK_PATH),
})

CHECKPOINT_REGISTRY_SIZE_WARN_BYTES = 5 * 1024 * 1024
CHECKPOINT_REGISTRY_SIZE_FAIL_BYTES = 10 * 1024 * 1024

# Paths whose modification triggers heightened review via the commit-scope check
# (gate B — sensitive-paths acknowledgement). Source of truth for
# ``scripts/validation/check_commit_scope.py``. Must stay in sync with the
# ``sensitive paths`` entry in ``CONTEXT.md`` ## Terms table (verified by
# ``tests/kb/test_commit_scope_check_paths.py``).
SENSITIVE_PATHS: tuple[str, ...] = (
    "wiki/",
    "schema/",
    "docs/decisions/",
    "AGENTS.md",
    ".github/copilot-instructions.md",
    "scripts/kb/contracts.py",
    "scripts/kb/write_utils.py",
    "raw/processed/SPEC.md",
    ".pre-commit-config.yaml",
    ".github/workflows/",
    ".github/actions/",
    ".jules/bolt.md",
    ".jules/sentinel.md",
    "scripts/fleet/package.json",
    "scripts/fleet/bun.lock",
    "scripts/fleet/bunfig.toml",
    "scripts/fleet/.npmrc",
)

# ADR-029 pytest migration ratchet. Decrement after each unittest-to-pytest
# migration; never raise without an ADR amendment.
MAX_UNITTEST_FILES = 51
# ADR-030 approval-flag migration ratchet. Count represents legacy script files
# still containing the deprecated approval-flag spelling.
MAX_APPROVAL_FLAG_SCRIPTS = 8


class TriggerType(StrEnum):
    """Checkpoint registry trigger types from ADR-026/ADR-027."""

    INTAKE_DRIVEN = "intake_driven"
    INFRASTRUCTURE_REVALIDATION = "infrastructure_revalidation"
    MANUAL_RESCAN = "manual_rescan"


class ArtifactType(StrEnum):
    """Wiki artifact types tracked by the checkpoint registry."""

    WIKI_ENTITY_PAGE = "wiki_entity_page"
    WIKI_CONCEPT_PAGE = "wiki_concept_page"
    WIKI_ANALYSIS_PAGE = "wiki_analysis_page"


DEPENDENCY_FINGERPRINT_SOURCES: dict[str, tuple[str, ...]] = {
    TriggerType.INFRASTRUCTURE_REVALIDATION.value: (
        ".github/workflows/ci-3-pr-producer.yml",
        ".github/skills/extract-entities-and-claims/**",
        ".github/skills/validate-wiki-governance/**",
        ".github/skills/synthesize-entity-page/**",
        ".github/skills/synthesize-concept-page/**",
    ),
}

class ArtifactMutability(StrEnum):
    """Allowed mutation modes for governed state artifacts."""

    APPEND_ONLY = "append_only"
    IMMUTABLE = "immutable"
    MUTABLE = "mutable"


class ArtifactWriteStrategy(StrEnum):
    """Required write mechanics for governed state artifacts."""

    APPEND_UNDER_LOCK = "append_under_lock"
    ATOMIC_REPLACE_UNDER_LOCK = "atomic_replace_under_lock"
    EXCLUSIVE_CREATE_WRITE_ONCE = "exclusive_create_write_once"


@dataclass(frozen=True, slots=True)
class GovernedArtifactContract:
    """Schema-backed contract for a governed state artifact."""

    artifact_id: str
    path: str
    schema_owner: str
    mutability: ArtifactMutability | str
    write_strategy: ArtifactWriteStrategy | str
    lock_path: str | None = WRITE_LOCK_PATH
    # Optional glob pattern for artifact families with dynamic path names
    # (e.g. ``raw/github-sources/*.source-registry.json``).  When set,
    # ``governed_artifact_contract_by_pattern()`` matches caller paths against
    # this pattern.  Exact-path lookup via ``governed_artifact_contract()``
    # still uses the ``path`` field and is unaffected.
    path_pattern: str | None = None

    def __post_init__(self) -> None:
        # object.__setattr__ is required to mutate fields on a frozen dataclass.
        # Callers may pass either a StrEnum member or a plain str; normalizing to str
        # here ensures comparisons against .value strings always work.
        object.__setattr__(self, "mutability", str(self.mutability))
        object.__setattr__(self, "write_strategy", str(self.write_strategy))
        # Cross-validate: EXCLUSIVE_CREATE_WRITE_ONCE implies IMMUTABLE.
        if str(self.write_strategy) == ArtifactWriteStrategy.EXCLUSIVE_CREATE_WRITE_ONCE and str(self.mutability) != ArtifactMutability.IMMUTABLE:
            raise ValueError(
                f"GovernedArtifactContract '{self.artifact_id}': "
                f"EXCLUSIVE_CREATE_WRITE_ONCE requires IMMUTABLE mutability, "
                f"got {self.mutability!r}"
            )


GOVERNED_ARTIFACT_CONTRACTS: tuple[GovernedArtifactContract, ...] = (
    GovernedArtifactContract(
        artifact_id="wiki-index",
        path="wiki/index.md",
        schema_owner="schema/taxonomy-contract.md",
        mutability=ArtifactMutability.MUTABLE,
        write_strategy=ArtifactWriteStrategy.ATOMIC_REPLACE_UNDER_LOCK,
    ),
    GovernedArtifactContract(
        artifact_id="wiki-log",
        path="wiki/log.md",
        schema_owner="schema/governed-artifact-contract.md",
        mutability=ArtifactMutability.APPEND_ONLY,
        write_strategy=ArtifactWriteStrategy.APPEND_UNDER_LOCK,
    ),
    GovernedArtifactContract(
        artifact_id="wiki-open-questions",
        path="wiki/open-questions.md",
        schema_owner="schema/governed-artifact-contract.md",
        mutability=ArtifactMutability.MUTABLE,
        write_strategy=ArtifactWriteStrategy.ATOMIC_REPLACE_UNDER_LOCK,
    ),
    GovernedArtifactContract(
        artifact_id="wiki-backlog",
        path="wiki/backlog.md",
        schema_owner="schema/governed-artifact-contract.md",
        mutability=ArtifactMutability.MUTABLE,
        write_strategy=ArtifactWriteStrategy.ATOMIC_REPLACE_UNDER_LOCK,
    ),
    GovernedArtifactContract(
        artifact_id="wiki-status",
        path="wiki/status.md",
        schema_owner="schema/governed-artifact-contract.md",
        mutability=ArtifactMutability.MUTABLE,
        write_strategy=ArtifactWriteStrategy.ATOMIC_REPLACE_UNDER_LOCK,
    ),
    # GitHub source monitoring artifacts (ADR-012)
    GovernedArtifactContract(
        artifact_id="github-source-registry",
        path="raw/github-sources",
        schema_owner="schema/github-source-registry-contract.md",
        mutability=ArtifactMutability.MUTABLE,
        write_strategy=ArtifactWriteStrategy.ATOMIC_REPLACE_UNDER_LOCK,
        lock_path="raw/.github-sources.lock",
        path_pattern="raw/github-sources/*.source-registry.json",
    ),
    GovernedArtifactContract(
        artifact_id="external-asset",
        path="raw/assets",
        schema_owner="docs/decisions/ADR-012-github-source-monitoring.md",
        mutability=ArtifactMutability.IMMUTABLE,
        write_strategy=ArtifactWriteStrategy.EXCLUSIVE_CREATE_WRITE_ONCE,
        lock_path=None,
        path_pattern="raw/assets/**",
    ),
    # Rejected source registry (ADR-013).
    # Declared IMMUTABLE because records are write-once at creation time.
    # The reconsidered_date field is the sole exception: it may be updated
    # via the manual reconsider-rejected-source workflow (not a
    # programmatic mutation through this contract's write strategy).
    GovernedArtifactContract(
        artifact_id="rejection-record",
        path="raw/rejected",
        schema_owner="schema/rejection-registry-contract.md",
        mutability=ArtifactMutability.IMMUTABLE,
        write_strategy=ArtifactWriteStrategy.EXCLUSIVE_CREATE_WRITE_ONCE,
        lock_path=REJECTION_REGISTRY_LOCK_PATH,
        path_pattern="raw/rejected/*.rejection.md",
    ),
    GovernedArtifactContract(
        artifact_id="wiki-processing-checkpoint-registry",
        path="raw/wiki-processing/wiki-processing-checkpoint-registry.json",
        schema_owner="schema/wiki-processing-checkpoint-registry-contract.md",
        mutability=ArtifactMutability.MUTABLE,
        write_strategy=ArtifactWriteStrategy.ATOMIC_REPLACE_UNDER_LOCK,
        lock_path=CHECKPOINT_REGISTRY_LOCK_PATH,
    ),
)
GOVERNED_ARTIFACT_IDS: tuple[str, ...] = tuple(
    artifact.artifact_id for artifact in GOVERNED_ARTIFACT_CONTRACTS
)
GOVERNED_ARTIFACT_PATHS: tuple[str, ...] = tuple(
    artifact.path for artifact in GOVERNED_ARTIFACT_CONTRACTS
)
_GOVERNED_ARTIFACTS_BY_PATH = {
    artifact.path: artifact for artifact in GOVERNED_ARTIFACT_CONTRACTS
}
_GOVERNED_ARTIFACTS_WITH_PATTERN = [
    artifact for artifact in GOVERNED_ARTIFACT_CONTRACTS if artifact.path_pattern
]


def governed_artifact_contract(path: str) -> GovernedArtifactContract | None:
    """Return the declared artifact contract for a repo-relative path (exact match)."""
    return _GOVERNED_ARTIFACTS_BY_PATH.get(path)


def governed_artifact_contract_by_pattern(path: str) -> GovernedArtifactContract | None:
    """Return the declared artifact contract for a repo-relative path using glob matching.

    Tries exact-path lookup first; if not found, checks ``path_pattern`` fields on
    artifact contracts using ``fnmatch.fnmatch``.  Returns the first match or ``None``.

    Use this for dynamic artifact paths (e.g., per-repo registry files, per-commit
    asset paths) where the exact path is not known at contract-declaration time.
    """
    if "\\" in path:
        return None  # Reject Windows separators/UNC forms
    if path.startswith("/"):
        return None  # Reject absolute paths
    if (
        len(path) >= 2
        and path[1] == ":"
        and path[0].isascii()
        and path[0].isalpha()
    ):
        return None  # Reject drive-prefixed paths (e.g., C:foo or C:/foo)
    # ⚡ Bolt: Replace array inclusion checks (O(N) allocation via split) with fast-path literal checks.
    # This avoids allocating list components when validating paths in a hot loop.
    if path == ".." or path.startswith("../") or path.endswith("/..") or "/../" in path:
        return None  # Reject traversal paths
    exact = _GOVERNED_ARTIFACTS_BY_PATH.get(path)
    if exact is not None:
        return exact
    for artifact in _GOVERNED_ARTIFACTS_WITH_PATTERN:
        if artifact.path_pattern and fnmatch.fnmatch(path, artifact.path_pattern):
            return artifact
    return None


class ResultStatus(StrEnum):
    """Machine-readable command status values."""

    WRITTEN = "written"
    NO_WRITE_POLICY = "no_write_policy"
    PARTIAL_SUCCESS = "partial_success"
    FAILED = "failed"


class ReasonCode(StrEnum):
    """Stable reason codes for policy and failure outcomes."""

    OK = "ok"
    POLICY_NOT_SATISFIED = "policy_not_satisfied"
    POLICY_CONFIDENCE_BELOW_MIN = "policy_confidence_below_min"
    POLICY_SOURCES_BELOW_MIN = "policy_sources_below_min"
    POLICY_UNRESOLVED_CONTRADICTION = "policy_unresolved_contradiction"
    LOCK_UNAVAILABLE = "lock_unavailable"
    PREREQ_MISSING_GHAW_READINESS = "prereq_missing:ghaw_readiness"
    PREREQ_MISSING_CONCURRENCY_GUARD = "prereq_missing:concurrency_guard"
    INVALID_INPUT = "invalid_input"
    PER_SOURCE_FAILURES = "per_source_failures"
    WRITE_FAILED = "write_failed"


REASON_CODES: tuple[str, ...] = tuple(reason.value for reason in ReasonCode)
RESULT_ENVELOPE_KEYS: tuple[str, ...] = (
    "status",
    "reason_code",
    "policy",
    "analysis_path",
    "index_updated",
    "log_appended",
    "sources",
)


class GitHubMonitorReasonCode(StrEnum):
    """Stable reason codes for the github_monitor script family (ADR-012)."""

    NO_DRIFT = "no_drift"
    DRIFT_DETECTED = "drift_detected"
    FETCH_FAILED = "fetch_failed"
    SHA256_MISMATCH = "sha256_mismatch"
    REGISTRY_LOCKED = "registry_locked"
    TRACKING_STATUS_ARCHIVED = "tracking_status_archived"
    UNREACHABLE = "unreachable"
    UNINITIALIZED_SOURCE = "uninitialized_source"
    NON_TEXT_CHANGE = "non_text_change"
    OVERSIZE_FILE = "oversize_file"


class DriveMonitorReasonCode(StrEnum):
    """Stable reason codes for the drive_monitor script family (ADR-021)."""

    NO_DRIFT = "no_drift"
    DRIFT_DETECTED = "drift_detected"
    FETCH_FAILED = "fetch_failed"
    EXPORT_FAILED = "export_failed"
    SHA256_MISMATCH = "sha256_mismatch"
    REGISTRY_LOCKED = "registry_locked"
    TRACKING_STATUS_ARCHIVED = "tracking_status_archived"
    UNINITIALIZED_SOURCE = "uninitialized_source"
    NON_TEXT_CHANGE = "non_text_change"
    OVERSIZE_FILE = "oversize_file"
    MIME_NOT_ALLOWED = "mime_not_allowed"
    FILE_TRASHED = "file_trashed"
    FILE_DELETED = "file_deleted"
    FILE_OUT_OF_SCOPE = "file_out_of_scope"
    PARENT_RESOLUTION_FAILED = "parent_resolution_failed"
    AUTH_FAILED = "auth_failed"


@dataclass(frozen=True, slots=True)
class ResultEnvelope:
    """Centralized machine-readable result envelope."""

    status: ResultStatus | str
    reason_code: ReasonCode | str
    policy: tuple[PolicyId | str, ...] = field(default_factory=tuple)
    analysis_path: str | None = None
    index_updated: bool = False
    log_appended: bool = False
    sources: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        # object.__setattr__ is required to mutate fields on a frozen dataclass.
        # Normalizing each field to str ensures comparisons against .value strings
        # work whether callers pass a StrEnum member or a plain string.
        object.__setattr__(self, "status", str(self.status))
        object.__setattr__(self, "reason_code", str(self.reason_code))
        object.__setattr__(self, "policy", tuple(str(policy_id) for policy_id in self.policy))
        object.__setattr__(self, "sources", tuple(self.sources))

    def to_dict(self) -> dict[str, Any]:
        """Serialize the envelope into a JSON-compatible dictionary."""
        return {
            "status": self.status,
            "reason_code": self.reason_code,
            "policy": list(self.policy),
            "analysis_path": self.analysis_path,
            "index_updated": self.index_updated,
            "log_appended": self.log_appended,
            "sources": list(self.sources),
        }

    def to_json(self) -> str:
        """Serialize the envelope into deterministic JSON."""
        return json.dumps(self.to_dict(), sort_keys=True)


__all__ = [
    "POLICY_IDENTIFIERS",
    "TOKEN_PROFILE_IDS",
    "WRITE_ALLOWLIST_PATHS",
    "GITHUB_MONITOR_WRITE_ALLOWLIST_PATHS",
    "CUSTOMIZATIONS_LOCK_PATH",
    "GITHUB_SOURCES_LOCK_PATH",
    "GOVERNANCE_META_LOCK_PATH",
    "GOVERNANCE_SIBLING_LOCKS",
    "CHECKPOINT_REGISTRY_LOCK_PATH",
    "CHECKPOINT_REGISTRY_SIZE_FAIL_BYTES",
    "CHECKPOINT_REGISTRY_SIZE_WARN_BYTES",
    "MAX_UNITTEST_FILES",
    "MAX_APPROVAL_FLAG_SCRIPTS",
    "DEPENDENCY_FINGERPRINT_SOURCES",
    "DRIVE_SOURCES_LOCK_PATH",
    "DRIVE_MONITOR_WRITE_ALLOWLIST_PATHS",
    "GOVERNANCE_LOCK_FILES",
    "REJECTION_REGISTRY_LOCK_PATH",
    "SENSITIVE_PATHS",
    "WRITE_LOCK_PATH",
    "GOVERNED_ARTIFACT_CONTRACTS",
    "GOVERNED_ARTIFACT_IDS",
    "GOVERNED_ARTIFACT_PATHS",
    "REASON_CODES",
    "RESULT_ENVELOPE_KEYS",
    "ArtifactMutability",
    "ArtifactWriteStrategy",
    "ArtifactType",
    "GovernedArtifactContract",
    "PolicyId",
    "TokenProfileId",
    "TriggerType",
    "ResultStatus",
    "ReasonCode",
    "GitHubMonitorReasonCode",
    "DriveMonitorReasonCode",
    "ResultEnvelope",
    "governed_artifact_contract",
    "governed_artifact_contract_by_pattern",
]
