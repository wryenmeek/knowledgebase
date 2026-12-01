# Architecture Decision Records

This directory captures durable architecture and governance decisions derived from
[`raw/processed/SPEC.md`](../../raw/processed/SPEC.md).

## ADR index

| ADR | Title | Status |
|---|---|---|
| [ADR-001](ADR-001-persistent-wiki-architecture.md) | Adopt a persistent repository-scoped wiki architecture | Accepted |
| [ADR-002](ADR-002-frontmatter-and-sourceref-contract.md) | Require frontmatter schema and canonical SourceRef provenance | Accepted |
| [ADR-003](ADR-003-policy-gated-query-persistence.md) | Enforce policy-gated query persistence with machine-readable envelopes | Accepted |
| [ADR-004](ADR-004-split-ci-workflow-governance.md) | Split CI governance into gatekeeper, analyst, and PR-producing workflows | Accepted — extended by ADR-015; extended by ADR-021 |
| [ADR-005](ADR-005-write-concurrency-guards.md) | Enforce write concurrency with workflow group and local file lock | Accepted — amended in-place; extended by ADR-031 |
| [ADR-006](ADR-006-authoritative-source-boundary.md) | Restrict authoritative ingestion scope to repository-local inputs | Accepted — extended by ADR-021 |
| [ADR-007](ADR-007-control-plane-layering-and-packaging.md) | Layer the wiki-curation control plane over deterministic scripts | Accepted — amended in-place |
| [ADR-008](ADR-008-agent-writes-to-framework-paths.md) | Authorize agent write paths for `.github/skills/**` and `docs/**` | Accepted |
| [ADR-009](ADR-009-canonical-identity-and-anchor-management.md) | Canonical identity, slug normalization, and redirect management | Accepted |
| [ADR-010](ADR-010-convert-sources-adr006-compliance-review.md) | ADR-006 compliance review for `convert_sources_to_md.py` | Accepted |
| [ADR-011](ADR-011-canonical-utility-reuse.md) | Canonical utility modules and single-definition rule for shared helpers | Accepted |
| [ADR-012](ADR-012-github-source-monitoring.md) | GitHub source monitoring pipeline | Accepted — amended in-place |
| [ADR-013](ADR-013-rejected-source-registry.md) | Rejected-source registry | Accepted |
| [ADR-014](ADR-014-hitl-afk-work-classification.md) | HITL/AFK work classification for wiki curation | Accepted |
| [ADR-015](ADR-015-extended-ci-trust-model.md) | Extend CI governance with framework-writer (CI-4) and GitHub-monitor (CI-5) | Accepted |
| [ADR-016](ADR-016-pre-commit-hooks-governance.md) | Use `pre-commit` framework for local governance hooks *(amended — reversed from raw git hooks)* | Accepted — amended in-place |
| [ADR-017](ADR-017-agent-persona-category-taxonomy.md) | Two-category agent persona taxonomy (kb-workflow / dev-support) | Accepted — amended in-place |
| [ADR-018](ADR-018-context-md-vocabulary-pattern.md) | CONTEXT.md files as structured agent-vocabulary artifacts | Accepted |
| [ADR-019](ADR-019-fleet-jules-orchestration.md) | Jules-based fleet orchestration for parallel issue-to-PR dispatch | Accepted — amended in-place: Phase 3 merge trigger changed to event-driven and security hardened (see § Amendment); amended in-place: Phase 2/3 pre-merge sanity checks added (see § Amendment 4); amended in-place: session mapping persisted to `fleet-state` (see § Amendment 5); extended by Amendment 3 (Phase 2a/2b auto-merge split; see § Amendment 3); extended by ADR-033 (label-driven dispatch adoption); extended by ADR-036 (fleet-orchestrator GitHub App identity — fleet workflows now use `FLEET_APP_*` instead of the `GH_APP_*` reference in the Layer 6 row body) |
| [ADR-020](ADR-020-post-mvp-package-family-criteria.md) | Criteria for approving post-MVP script package families | Accepted — amended in-place |
| [ADR-021](ADR-021-google-drive-source-monitoring.md) | Google Drive source monitoring pipeline | Accepted — amended in-place |
| [ADR-022](ADR-022-afk-uses-scripts-hitl-uses-copilot-cli.md) | AFK automation uses deterministic scripts; Copilot CLI reserved for HITL | Accepted — amended in-place |
| [ADR-023](ADR-023-batch-query-persistence-design.md) | Batch query persistence — single-lock, partial-failure, and size-limit design | Accepted — extends ADR-003 |
| [ADR-024](ADR-024-synthesis-curator-stage-design.md) | Synthesis Curator stage design — LLM entity/concept extraction in CI-3 | Accepted — amended in-place |
| [ADR-025](ADR-025-runtime-budget-contract-scope.md) | Runtime-budget contract scope and CI parity | Accepted — amended in-place |
| [ADR-026](ADR-026-wiki-processing-checkpoint-registry.md) | Wiki processing checkpoint registry for resumed and revalidated synthesis | Accepted — extended by ADR-027; amended in-place |
| [ADR-027](ADR-027-infrastructure-validation-trigger-model.md) | Infrastructure validation trigger model for CI-3 | Accepted |
| [ADR-028](ADR-028-instruction-locality-ladder.md) | Instruction locality ladder for the knowledgebase AI ecosystem | Accepted (Phase 1.5 compliance-evidence prerequisite explicitly waived — see § Open questions). |
| [ADR-029](ADR-029-test-framework-conventions.md) | Test framework conventions | Accepted — amended in-place |
| [ADR-030](ADR-030-cli-write-confirmation.md) | CLI write-confirmation flag migration | Accepted — amended in-place |
| [ADR-031](ADR-031-lock-holder-pid-tracking.md) | Lock holder PID/start-time tracking for lock-unavailable UX | Accepted — extends ADR-005 |
| [ADR-032](ADR-032-fleet-quota-saturation-soft-warn.md) | Fleet quota-saturation soft-warn exit code for bare FAILED_PRECONDITION | Accepted — extends ADR-019; amended in-place |
| [ADR-033](ADR-033-fleet-label-driven-dispatch-adoption.md) | Fleet label-driven dispatch adoption with 3-strikes abort | Accepted — extends ADR-019; amended in-place |
| [ADR-034](ADR-034-fleet-no-notification-on-quota-saturation.md) | Fleet no-notification policy on quota saturation | Accepted — extends ADR-032 |
| [ADR-035](ADR-035-tier-3-multi-provider-fallback-deferral.md) | Tier 3 multi-provider implementation-agent fallback — 30-day deferral | Accepted — amended in-place |
| [ADR-036](ADR-036-fleet-orchestrator-github-app-identity.md) | Fleet orchestrator GitHub App identity | Accepted — amended in-place: extend sensitive-path defense to `.github/actions/**` (see § Amendment); extends ADR-019 and resolves Issue #310 |
| [ADR-037](ADR-037-jules-persona-memory-learning.md) | Jules persona memory learning loop governance | Accepted — extends ADR-005, ADR-019, ADR-022, ADR-028 |
| [ADR-038](ADR-038-infigraph-cli-integration-policy.md) | Infigraph CLI integration policy | Proposed |
| [ADR-039](ADR-039-infigraph-graph-state-and-security.md) | Infigraph graph state, freshness, worktree isolation, locks, and security | Proposed |
| [ADR-040](ADR-040-infigraph-ci7-advisory-lane.md) | Infigraph CI lane (CI-7) definition | Proposed — amends ADR-004 on acceptance |
| [ADR-041](ADR-041-infigraph-pre-commit-integration.md) | Infigraph pre-commit integration | Proposed |
