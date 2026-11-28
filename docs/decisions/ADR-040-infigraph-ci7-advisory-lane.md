# ADR-040: Infigraph CI lane (CI-7) definition

**Date:** 2026-11-28

## Status

Proposed — amends ADR-004 on acceptance

Operator approved drafting on 2026-11-28 via #602. Ratification to Accepted
is a later human step. This ADR is item 3 of the "Required ADR sequence" in
[`docs/ideas/infigraph-agent-ci-integration.md`](../ideas/infigraph-agent-ci-integration.md).

## Context

ADR-004 defines CI-1 through CI-3, and ADR-015 and ADR-021 extend it with
CI-4 through CI-6. No current ADR defines an Infigraph CI lane, artifact
schema, or exit statuses (proposal conflict matrix: ADR-004, ADR-015,
ADR-016). The proposal starts with a non-blocking Infigraph analysis job for
`knowledgebase` using the standalone CLI (ADR-038), with graph-state rules
from ADR-039.

## Decision

### ADR-004 amendment

This ADR **amends ADR-004** by adding:

- **CI-7:** read-only advisory Infigraph analysis (`tp-infigraph-analyst`).

ADR-004 itself is **not edited** while this ADR is Proposed. The amendment is
applied — adding the CI-7 bullet to ADR-004's Decision list, its Status line,
and its README index row — when this ADR is accepted.

### Lane scope

- Read-only and advisory. CI-7 does not publish PR comments; if PR comments
  are later desired, a separately trust-gated, minimally scoped publisher is
  used.
- Runs on every qualifying pull-request update. Only the receipt bound to the
  current head SHA is valid at merge time.
- Pilot qualifying changes: `scripts/**/*.py`,
  `.github/skills/**/logic/**/*.py`, and `scripts/fleet/**/*.ts`. Workflow
  YAML and Markdown are excluded. Documentation-only, test-only, generated,
  lockfile, and CI-only changes are initially exempt.
- After the verified release is installed, the job can report (where
  supported): semantic or structural diff information; affected symbols and
  tests; caller/callee and dependency impact; API or route surface changes;
  security or taint findings; complexity changes; and dead-code or
  unused-reference findings.

### Comparative analysis

Materialize the PR commit and the recorded base SHA in separate temporary
directories, each with its own `.infigraph/` state; never share mutable graph
storage between them; remove both checkouts and graph directories when the
job ends (ADR-039). The comparison is valid only when the indexed base commit
equals the authoritative base SHA and the indexed head commit equals the PR
head SHA; graph age is a separate retention/refresh constraint.

The PR head must incorporate current `main` before the complete receipt is
produced; CI-7 then rebuilds the graph and binds the receipt to the updated
head SHA. The pilot does not introduce GitHub merge queue; if merge queue is
adopted later, CI-7 must also run on `merge_group` and bind evidence to the
merge-group SHA.

### Exit statuses

- **Exit `0`:** analysis completes, including neutral and warning (advisory)
  findings.
- **Nonzero:** required analysis cannot run or cannot produce a valid
  receipt. This includes installation failure, unsupported required
  capabilities, stale or missing graph state, timeout, command failure,
  malformed output, baseline comparison failure, and any other condition that
  prevents a valid analysis.

Graph infrastructure unavailability is a distinct reported failure state,
not a finding. The receipt distinguishes `analysis_complete` from
`analysis_unavailable` and `analysis_failed`. Specific nonzero exit-code
values are an open requirement; they must be defined by the wrapper against
the verified CLI's exit behavior.

### Artifact schema

- Raw logs are published as separate CI artifacts. The wrapper normalizes
  supported CLI results into the receipt schema.
- CI-7 contributes an optional `infigraph` section to the existing
  `cross-functional-review-evidence/<head-sha>.json` receipt. The section
  contains only:
  - PR number;
  - authoritative base SHA and PR head SHA;
  - separately indexed base and head commits;
  - Infigraph version and CLI command profile;
  - qualifying changed-file list or hash;
  - graph state (`analysis_complete`, `analysis_unavailable`, or
    `analysis_failed`) and failure reason when applicable;
  - analysis timestamp and duration;
  - summarized impacts;
  - fallback used; and
  - explicit advisory status.
- Raw source, full graph exports, and verbose logs are not placed in the
  receipt; publish them as CI artifacts when needed.

### Blocking rules

- **No second merge gate.** The existing cross-functional review gate remains
  the sole merge-time authority.
- CI-7 is non-blocking during the pilot. A failed CI-7 job preserves the
  conventional source-and-test review path.
- For a qualifying change, the existing cross-functional review merge-gate
  validation must require proof that `infigraph-code-intelligence` ran and
  must:
  - reject an absent or SHA-mismatched `infigraph` section (analyzed head SHA
    and indexed head commit must equal the PR head SHA);
  - accept a commit-bound section whose explicit state is
    `analysis_unavailable` or `analysis_failed` during the pilot; and
  - not require findings to be clean.
- When CI-7 reports a stale or unavailable graph, the CI-7 job fails, records
  the state and failure reason in the `infigraph` section, and conventional
  source and test review is required.

### Promotion

Re-evaluate blocking only after the pilot (at least 10 qualifying PRs) has
measured availability, freshness, false positives, missed impacts, and
reviewer usefulness against a ratified promotion threshold. Promote the
receipt requirement only when: a commit-bound receipt is produced for at
least 95% of qualifying PRs; median runtime stays within the agreed budget;
reviewers identify material impact or validation value; and stale or
unavailable graph state always preserves the conventional source-and-test
review path. Individual findings remain advisory until separately calibrated.
Required checks for security or contract findings are considered only when
they meet the agreed precision threshold.

## Alternatives considered

### Separate Infigraph receipt gate

- **Rejected:** creates a second merge gate; the existing cross-functional
  review receipt is extended instead.

### Blocking on findings from the start

- **Rejected:** complexity, dead-code, and impact findings are uncalibrated.

### Fold Infigraph into CI-2 (`tp-analyst-readonly`)

- **Not adopted:** the proposal's governance integration table states that
  the advisory lane requires a CI-7 definition via ADR amendment.

## Consequences

### Positive

- Graph-backed impact evidence reaches reviewers without becoming a merge
  blocker during the pilot.
- Receipts are commit-bound, so stale evidence cannot satisfy the gate.

### Negative / Trade-offs

- The cross-functional review merge-gate validation must be extended to
  validate the `infigraph` section for qualifying changes.
- Authors must keep qualifying PR heads current with `main` for a valid
  receipt.
- The CI-7 job may show red while not blocking merge, which reviewers must
  learn to interpret.

## Open questions

- What machine-readable output and exit statuses are stable for CI in the
  approved release?
- What is the agreed median runtime budget and precision threshold?
- What are the concrete nonzero exit-code values for each failure class?

## Related decisions

- ADR-004 — split CI workflow governance (amended by this ADR on acceptance)
- ADR-015, ADR-021 — prior CI lane extensions
- ADR-038 — Infigraph CLI integration policy
- ADR-039 — Infigraph graph state, freshness, worktree isolation, locks, and security

## References

- [`docs/ideas/infigraph-agent-ci-integration.md`](../ideas/infigraph-agent-ci-integration.md)
- Issues #597–#602
