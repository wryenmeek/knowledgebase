# ADR-041: Infigraph pre-commit integration

**Date:** 2026-11-28

## Status

Proposed

Operator approved drafting on 2026-11-28 via #602. Ratification to Accepted
is a later human step. This ADR is item 4 of the "Required ADR sequence" in
[`docs/ideas/infigraph-agent-ci-integration.md`](../ideas/infigraph-agent-ci-integration.md).

## Context

ADR-016 (as amended) governs local hooks through the `pre-commit` framework
and `.pre-commit-config.yaml`, with hook scripts under `scripts/hooks/`. The
Infigraph proposal targets "lightweight local warnings → comprehensive PR
review → authoritative nightly/main-branch graph". Local checks must stay
within the repository's agreed latency limit, and a commit must not depend on
a graph service.

## Decision

### Placement

- Add the Infigraph hook to `.pre-commit-config.yaml` under the existing
  `repos: - repo: local` block, coexisting with the hooks governed by
  ADR-016 (locality-ratchet, frontmatter-validation, detect-secrets, and
  others).
- The hook script follows the `scripts/hooks/` pattern and is registered in
  the pre-commit framework, not run as a parallel hook system.
- The hook is an optional lightweight local warning hook (rollout step 7),
  added after the skill and advisory CI pilot steps.

### Permitted behavior

The wrapper may:

- detect whether source files covered by the check changed;
- report that the local graph is unavailable or stale;
- run one narrowly scoped security or structural check; and
- skip graph work for documentation-only or unrelated changes.

### Skip conditions and failure behavior

- Fast docs-only skip path.
- With a warm graph, run targeted checks only.
- When the graph is stale or unavailable, use conservative changed-file
  checks rather than blocking or indexing the repository.
- Never block a commit only because an Infigraph interface is unavailable.
- Never perform a cross-repository index.
- Any other blocking behavior must be documented and measured before
  adoption.

### File filters (open requirement)

The proposal does not fix the hook's file filter. The natural starting point
is the CI-7 pilot qualifying set (`scripts/**/*.py`,
`.github/skills/**/logic/**/*.py`, `scripts/fleet/**/*.ts`; ADR-040), but the
final filter must be set when the hook is implemented and recorded here on
acceptance.

### Time budget (open requirement)

The hook must stay within the repository's agreed latency limit. The proposal
does not state a numeric budget; it must be agreed and recorded before the
hook is added.

## Alternatives considered

### Standalone git hook outside the pre-commit framework

- **Rejected:** ADR-016 (as amended) requires hooks to use the
  `.pre-commit-config.yaml` framework; the Infigraph hook integrates rather
  than replaces.

### Blocking hook that refreshes or indexes on commit

- **Rejected:** violates the latency limit and the rule that commits must not
  depend on a graph service.

## Consequences

### Positive

- Developers get early, cheap warnings without a commit-time dependency on
  Infigraph.
- Hook governance stays in one framework.

### Negative / Trade-offs

- Local warnings are best-effort; CI-7 (ADR-040) remains the comprehensive
  PR-level analysis.
- File filter and time budget remain undefined until implementation.

## Open questions

- What numeric time budget applies to the hook?
- What exact file filter does the hook use?
- Which single narrowly scoped security or structural check does the verified
  CLI support for local use?

## Related decisions

- ADR-016 — pre-commit hooks governance
- ADR-038 — Infigraph CLI integration policy
- ADR-039 — Infigraph graph state, freshness, worktree isolation, locks, and security
- ADR-040 — Infigraph CI lane (CI-7) definition

## References

- [`docs/ideas/infigraph-agent-ci-integration.md`](../ideas/infigraph-agent-ci-integration.md)
- Issues #597–#602
