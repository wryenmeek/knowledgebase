# ADR-039: Infigraph graph state, freshness, worktree isolation, locks, and security

**Date:** 2026-11-28

## Status

Proposed

Operator approved drafting on 2026-11-28 via #602. Ratification to Accepted
is a later human step. This ADR is item 2 of the "Required ADR sequence" in
[`docs/ideas/infigraph-agent-ci-integration.md`](../ideas/infigraph-agent-ci-integration.md).

## Context

ADR-038 defines the Infigraph CLI integration policy. Graph-backed analysis is
only trustworthy when the graph represents the exact commit under analysis.
Every worktree may represent a different branch state, and sharing one mutable
graph between independently changing worktrees can mix branch states,
sessions, and caches.

The proposal's conflict matrix records that freshness, worktree isolation,
storage, and lock behavior are not ratified by ADR-005 or ADR-031, and that
ADR-012, ADR-021, and ADR-036 do not define Infigraph authentication,
storage locations, retention, or cross-repository boundaries.

## Decision

### Graph identity and age

- **Identity:** the indexed commit must equal the commit being analyzed.
- **Age:** a separate retention/refresh constraint. The implementation must
  define the maximum acceptable age for an otherwise commit-matching index.
  The maximum age is an **open requirement** (see § Open questions).
- A graph that fails either check is stale; consumers fall back per ADR-038.

### Per-worktree storage

Local graph state is scoped to the indexed checkout:

```text
worktree-main/.infigraph/
worktree-agent-1/.infigraph/
worktree-agent-2/.infigraph/
```

- Multiple independently changing worktrees must not point at one mutable
  `.infigraph/` directory.
- `.infigraph/` is ignored and uncommitted.
- Create or refresh it on demand for each worktree; index incrementally after
  checkout when the indexer supports it.
- Remove it when the worktree is removed; retain it for long-lived worktrees
  when the storage cost is acceptable.

### Locks and stale recovery

- Graph state and refresh locks are kept per worktree.
- A fresh graph skips refresh.
- An expired lock can be recovered by the next requester.

Concrete lock paths and the expiry interval are **open requirements**; they
depend on verified Infigraph storage and concurrency behavior.

### Branch-versus-base comparison

- Compare the current worktree `HEAD` graph with a graph for the pull request
  base SHA supplied by the hosting platform.
- The analyzed `HEAD` SHA must equal the branch graph's indexed commit, and
  the authoritative base SHA must equal the baseline graph's indexed commit.
  Age is evaluated separately for each graph.
- The baseline may be materialized from another checkout, but its commit must
  be recorded and verified separately from the branch graph.
- Never use an arbitrary local `main` checkout as a substitute for the
  authoritative PR base.
- In CI, the PR commit and the base SHA are materialized in separate
  temporary directories, each with its own `.infigraph/` state; both
  checkouts and graph directories are removed when the job ends (ADR-040).

### Security and source retention

- Never expose secrets or write graph state into the repository.
- Receipts carry summaries only; raw source, full graph exports, and verbose
  logs are not placed in receipts (ADR-040).
- Infigraph does not replace Gitleaks, dependency auditing, Terraform
  validation, language linters, unit/integration tests, or branch protection
  checks; `@security-auditor` combines
  graph evidence with established security validators.
- Remote storage, webhook synchronization, authentication, and
  machine-readable output are not assumed until verified against the approved
  release and authoritative documentation.
- Features that require external APIs or team-wide servers (for example
  LLM-augmented review or a shared web UI) require separate security review
  before deployment.

### Deferred

- Continuously refreshed main-branch graphs, nightly or post-merge indexing,
  webhook-triggered reindexing, remote storage, namespacing, retention, and
  concurrency for shared graphs require an explicit implementation design
  after the corresponding Infigraph features are verified.
- Session continuity storage (ADR-038).
- Cross-repository graphs and central graph storage.

## Alternatives considered

### One shared mutable `.infigraph/` across worktrees

- **Pros:** less disk use and indexing time.
- **Cons:** mixes branch states, sessions, and caches; breaks commit identity.
- **Rejected.**

### Use local `main` as the PR baseline

- **Pros:** no extra checkout.
- **Cons:** local `main` may not equal the authoritative PR base SHA.
- **Rejected.**

## Consequences

### Positive

- Branch-accurate analysis in local worktrees and CI.
- Stale or mismatched graphs are detectable and reported instead of silently
  trusted.

### Negative / Trade-offs

- Per-worktree indexing costs disk and time.
- Storage locations, lock paths, and maximum age cannot be finalized until
  the approved release is verified.

## Open questions

- How does the tool represent index freshness? What is the maximum allowed
  age?
- Where does the tool store graph data, embeddings, sessions, and caches? Can
  the operator configure these locations?
- Is `.infigraph/` automatically created, safely concurrent, portable, and
  suitable for per-worktree use?
- How does the tool handle secrets, source retention, and access control?
- Can branch and pull-request graphs be isolated from the selected PR-base
  graph?
- What is the supported webhook or event-driven reindex model, if any?
- Is `.infigraph/` already covered by `.gitignore`, or must it be added?

## Related decisions

- ADR-005 — write concurrency guards
- ADR-031 — lock holder PID tracking
- ADR-012, ADR-021, ADR-036 — security and identity boundaries
- ADR-038 — Infigraph CLI integration policy
- ADR-040 — Infigraph CI lane (CI-7) definition

## References

- [`docs/ideas/infigraph-agent-ci-integration.md`](../ideas/infigraph-agent-ci-integration.md)
- Issues #597–#602
