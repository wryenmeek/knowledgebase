# ADR-038: Infigraph CLI integration policy

**Date:** 2026-11-28

## Status

Proposed

Operator approved drafting on 2026-11-28 via #602. Ratification to Accepted
is a later human step. This ADR is item 1 of the "Required ADR sequence" in
[`docs/ideas/infigraph-agent-ci-integration.md`](../ideas/infigraph-agent-ci-integration.md).

## Context

The `knowledgebase` repository contains executable Python and TypeScript
surfaces alongside documentation and governance. Agents often rediscover
call and dependency relationships by searching text, reading many files, and
inferring dependency paths. That process makes repository-wide impact hard
to assess consistently, makes affected-test discovery easy to miss, and
tempts authors to grow always-on instructions with discovery procedure.

Infigraph provides a CLI that can index source files and their relationships
(the "graph"). The design proposal evaluates it as an aid for agents to find
symbols, relationships, architecture, and change impact. It does not replace
source inspection, existing deterministic validators, or human review.

The proposal's adoption gates (§ "Adoption decision gates") require that a
`knowledgebase` ADR resolve CLI placement and pilot behavior (gate 1) and that
the knowledgebase ADR sequence be ratified (gate 2) before graph-first
guidance becomes normative. No current ADR defines the supported analysis
tasks, command profile, or fallback rules.

## Decision

### Interface and scope

- The initial integration uses the **Infigraph CLI only**. MCP is outside the
  initial rollout: no MCP server, MCP adapter, or CLI/MCP parity test is
  required for the pilot. Any later agent-facing MCP adoption requires a
  separate decision that defines supported task categories and normalized
  parity tests.
- The initial integration is limited to `knowledgebase`. Cross-repository
  analysis, groups, and central graph storage are deferred.

### Verified command profile (open requirement)

The approved Infigraph release is resolved during setup rather than assumed
from a historical version. Setup must record the installed version,
installation source, and checksum when available, and must verify the CLI
commands, index lifecycle, freshness metadata, output formats, licensing, and
security model. **Unsupported commands, flags, output formats, and exit-code
assumptions are not used.** Context-compression configuration (`summary` or
`aggressive`) in `.infigraph/config.toml` is applied only if the verified
release supports it.

This ADR does not enumerate CLI commands or flags. The verified command
profile is an open requirement to be recorded when setup completes (see
§ Open questions).

### Supported analysis tasks

The reusable skill `.github/skills/infigraph-code-intelligence/SKILL.md`
covers tasks involving:

- architecture discovery;
- debugging unfamiliar code;
- refactoring;
- API, route, or MCP tool changes;
- executable script and infrastructure impact analysis when applicable;
- test planning; and
- pull-request review.

### Policy rules

- Use the approved Infigraph CLI first for structural discovery when it is
  available and the graph meets the freshness limit defined in ADR-039.
- Use source files and deterministic tools to verify findings that affect a
  decision.
- Use repository search (`rg`, `grep`, `find`, source reads, and existing
  repository tools) when the graph is absent, stale, incomplete, or not
  suitable for an exact text check.
- Never treat an empty graph result as proof that a symbol or reference does
  not exist.
- Never expose secrets or write graph state into the repository.
- Report graph freshness, unsupported capabilities, and fallback use in agent
  output and CI artifacts.

### Skill procedure (CLI-only, stateless)

1. Check whether the approved Infigraph CLI is available and whether its
   verified command profile supports the requested task.
2. Record the current repository, branch, commit, and worktree.
3. Check the graph scope, require its indexed commit to equal the current
   commit, and evaluate the graph's age against the separate retention/refresh
   limit.
4. Use the CLI to find symbols, references, callers, callees, dependencies,
   or impact when the capability is supported.
5. Read the exact implementation and the tests for the changed code.
6. Report fallback use, stale data, unsupported capabilities, and the
   knowledgebase-only scope.
7. Run deterministic validation before making a recommendation.

The skill records only the commit-bound CI receipt (ADR-040). Session
continuity (`save_session` / `get_latest_session`) is deferred until the
pilot demonstrates value and a separate decision resolves retention, storage,
and access boundaries.

### Instruction placement

- Policy lives in the `knowledgebase` governance layer (this ADR), not in one
  agent persona. Paths, index commands, exclusions, and runtime details live
  in local knowledgebase instructions.
- During the pilot, guidance is **skill-only** (Locality 2 under ADR-028). No
  always-on routing rule is added to `.github/copilot-instructions.md` or
  `AGENTS.md`. Any later routing-rule edit at Locality 4 must follow ADR-028:
  paired equivalent deletion or a cited `Locality-4-Justification:` trailer.
- The skill is wired through the repository's normal skill discovery,
  lifecycle, intent, and `CONTEXT.md` conventions before the pilot begins,
  and must not depend on MCP.
- Specialized personas reference the skill rather than reproduce its
  procedure: `@code-reviewer`, `@solutions-architect`, `@test-engineer`,
  `@security-auditor`, and `@documentation-engineer`.
- Any `logic/**` scripts in the skill directory require an `AGENTS.md`
  write-surface matrix row.
- Wiki-focused skills (`retrieve-from-index`, `update-index`,
  `search-and-discovery-optimization`, `suggest-backlinks`,
  `check-link-topology`) are not replaced. Infigraph targets code symbols;
  those skills target wiki pages. Wiki retrieval/topology work and
  code-symbol analysis are separate routes; a request connecting wiki content
  to code uses both, and contradictory cross-domain wording requires human
  clarification.

### Pilot and promotion

The pilot is advisory, `knowledgebase`-only, and runs across at least 10
qualifying PRs (qualifying paths are defined in ADR-040). It measures runtime,
stale-index rate, false-positive rate, missed-impact rate, and developer
usefulness. The post-pilot decision on whether Infigraph remains advisory or
becomes required must be explicit, based on recorded pilot measures and a
ratified promotion threshold, and must not be inferred from a single
successful run or the absence of findings.

## Alternatives considered

### Always-on routing rule in `AGENTS.md` or `.github/copilot-instructions.md`

- **Pros:** every agent sees the guidance.
- **Cons:** always-on token cost, ADR-028 Locality-4 exceptions, and a
  permanent global rule before the pilot has measured use.
- **Rejected for the pilot:** the skill-only approach keeps the procedure at
  Locality 2.

### MCP-first or CLI/MCP parity in the initial rollout

- **Pros:** direct agent tool calls.
- **Cons:** some organizations or environments prohibit MCP servers; parity
  testing adds scope before value is demonstrated.
- **Deferred:** MCP requires a separate decision.

### Duplicating the procedure in each persona

- **Rejected:** creates duplicated guidance and drift; personas reference the
  skill instead.

## Consequences

### Positive

- Graph-assisted discovery is available when the CLI is installed and the
  graph matches the analyzed commit, with documented fallback.
- Policy is short and centralized; procedure lives in one skill.
- No remote service is required for local development.

### Negative / Trade-offs

- The verified command profile is unknown until setup completes; the skill
  cannot be finalized until then.
- Agents must report freshness and fallback state, adding output overhead.

### Deferred

- **Cross-repository rollout and template distribution** (required ADR
  sequence item 5) is deferred. Whether guidance is copied per repository,
  distributed through templates, or maintained centrally will be decided in a
  later ADR only if future repository adoption is separately approved. The
  compatibility statement for the pinned `mct-ai-eoc` import-DAG reference
  (item 6) is deferred with it.
- MCP adoption and the post-initial feature roadmap (proposal phases 2–5).

## Open questions

- What exact Infigraph CLI commands, flags, exit codes, and output formats are
  available in the current approved release?
- Does indexing support the Python and TypeScript surfaces included in the
  pilot?
- Which findings are deterministic? Which findings are advisory or
  model-based?
- Does Infigraph provide an official GitHub Action, Jenkins integration, or
  reusable CLI wrapper?

Until these are answered from authoritative documentation and a working
pilot, Infigraph guidance remains opt-in and fallback-friendly.

## Related decisions

- ADR-004 — split CI workflow governance (amended by ADR-040)
- ADR-016 — pre-commit hooks governance (see ADR-041)
- ADR-028 — instruction locality ladder
- ADR-039 — Infigraph graph state, freshness, worktree isolation, locks, and security
- ADR-040 — Infigraph CI lane (CI-7) definition
- ADR-041 — Infigraph pre-commit integration

## References

- [`docs/ideas/infigraph-agent-ci-integration.md`](../ideas/infigraph-agent-ci-integration.md)
- Issues #597–#602
