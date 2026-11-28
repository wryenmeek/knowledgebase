---
scope: research
last_updated: 2026-11-28
---

# Bun and TypeScript conventions for human–agent collaboration in `scripts/fleet/`

**Status:** Research complete. Recommendations need approval. No code, workflow, or instruction changes are made here.
**Issue:** [#562](https://github.com/wryenmeek/knowledgebase/issues/562)
**Repository baseline:** `origin/main` @ `b489001` (2026-11-28)
**Method:** `.github/skills/verified-research/SKILL.md`, Phases 1–7

> **How to read this report.** Each claim has one of four labels:
> **[REPO]** is a current repository fact, cited by file and line.
> **[ADR]** is an existing ADR requirement.
> **[EXT]** is an external Bun or TypeScript fact, cited from a primary source in § Sources.
> **[PROPOSAL]** is this report's recommendation, which needs separate approval.
> **[OBSERVED]** marks a result measured in this session by running a command.

---

## 1. Scope, sources, and environment

### Research questions (from the issue body)

| # | Question |
|---|---|
| Q1 | When should this repository use TypeScript/Bun instead of the established Python runtime? |
| Q2 | What should be the canonical Bun test runner and conventions for `bun:test` tests? |
| Q3 | Which `package.json` scripts, Bun version pinning, lockfile, `tsconfig`, and build/test commands should be required? |
| Q4 | Which conventions improve agent/human collaboration: package boundaries, deterministic tests, fixtures/mocks, safe environment handling, reproducible CI, ownership and documentation? |
| Q5 | How should Bun tests work alongside the Python pytest suite without implying that either runner covers the other? |
| Q6 | What security, supply-chain, dependency, and CI considerations are specific to Bun/TypeScript? |
| Q7 | Should the result amend ADR-019/ADR-007, or become a new ADR for TypeScript/Bun conventions? |

### Primary sources

External documentation was read from the documentation **source files** at pinned commits, because `bun.com` and `typescriptlang.org` did not resolve from this environment. The canonical URLs are listed with them.

| ID | Source | Canonical URL | Pinned source read |
|---|---|---|---|
| B-ENV | Bun: Environment variables | https://bun.com/docs/runtime/environment-variables | `oven-sh/bun@e3bbc3f` `docs/runtime/environment-variables.mdx` |
| B-TS | Bun: TypeScript | https://bun.com/docs/typescript | `docs/typescript.mdx`, `docs/runtime/typescript.mdx` |
| B-TS6 | Bun: TypeScript 6 and 7 | https://bun.com/docs/typescript-6 | `docs/typescript-6.mdx` |
| B-CHECK | Bun: `bun check` | https://bun.com/docs/runtime/check | `docs/runtime/check.mdx` |
| B-BUILD | Bun: Bundler | https://bun.com/docs/bundler | `docs/bundler/index.mdx` |
| B-LOCK | Bun: Lockfile | https://bun.com/docs/pm/lockfile | `docs/pm/lockfile.mdx` |
| B-INSTALL | Bun: `bun install` | https://bun.com/docs/pm/cli/install | `docs/pm/cli/install.mdx` |
| B-LIFE | Bun: Lifecycle scripts | https://bun.com/docs/pm/lifecycle | `docs/pm/lifecycle.mdx` |
| B-SCAN | Bun: Security Scanner API | https://bun.com/docs/pm/security-scanner-api | `docs/pm/security-scanner-api.mdx` |
| B-CI | Bun: GitHub Actions guide | https://bun.com/docs/guides/install/cicd | `docs/guides/install/cicd.mdx` |
| B-DISC | Bun test: discovery | https://bun.com/docs/test/discovery | `docs/test/discovery.mdx` |
| B-MOCK | Bun test: mocks | https://bun.com/docs/test/mocks | `docs/test/mocks.mdx` |
| B-RT | Bun test: runtime behavior | https://bun.com/docs/test/runtime-behavior | `docs/test/runtime-behavior.mdx` |
| B-COV | Bun test: code coverage | https://bun.com/docs/test/code-coverage | `docs/test/code-coverage.mdx` |
| B-BUNFIG | Bun: `bunfig.toml` | https://bun.com/docs/runtime/bunfig | `docs/runtime/bunfig.mdx` |
| B-AUTO | Bun: auto-install | https://bun.com/docs/runtime/auto-install | `docs/runtime/auto-install.mdx` |
| SETUP | `oven-sh/setup-bun` README | https://github.com/oven-sh/setup-bun#readme | `main` branch README |
| TS-ATE | TSConfig: `allowImportingTsExtensions` | https://www.typescriptlang.org/tsconfig/#allowImportingTsExtensions | `microsoft/TypeScript-Website@bfee36f` `packages/tsconfig-reference/copy/en/options/allowImportingTsExtensions.md` |
| TS-NE | TSConfig: `noEmit` | https://www.typescriptlang.org/tsconfig/#noEmit | same repo, `noEmit.md` |
| TS-VMS | TSConfig: `verbatimModuleSyntax` | https://www.typescriptlang.org/tsconfig/#verbatimModuleSyntax | same repo, `verbatimModuleSyntax.md` |
| TS-TYPES | TSConfig: `types` | https://www.typescriptlang.org/tsconfig/#types | same repo, `types.md` |

**Version caveat (important).** The Bun docs at `main` describe Bun 1.4-era behavior. The repository pins **Bun 1.3.1** in every workflow ([REPO] e.g. `.github/workflows/copilot-setup-steps.yml:40`). Every Bun feature recommended below was tested against the Bun **1.3.1** release binary (`github.com/oven-sh/bun/releases/download/bun-v1.3.1/bun-linux-x64.zip`). Where 1.3.1 differs from the current docs, the report says so.

### Observed commands (this session, `scripts/fleet/`, Bun 1.3.1 unless noted)

| Command | Result |
|---|---|
| `bun install --frozen-lockfile` | `Checked 47 installs across 48 packages (no changes)` — lockfile matches `package.json`. |
| `bun test` (hermetic env: `bun` on `PATH`, no injected git signing config) | **558 pass, 0 fail, 39 files**. |
| `bun test --randomize --seed={1,2,3}` | 558 pass, 0 fail on all three seeds. |
| `bun test --coverage` | `All files` 81.08 % funcs, 75.78 % lines. This covers only the files the tests load. |
| `bun test` in the agent sandbox (injected `GIT_CONFIG_*` with `commit.gpgsign=true`, `bun` not on `PATH`) | 16 fail, then 10 fail after unsetting `GIT_CONFIG_COUNT`, then 0 fail after adding `bun` to `PATH`. See § 4 G5. |
| `bun build --target bun fleet-plan.ts fleet-dispatch.ts fleet-merge.ts --outdir …` | Succeeds. |
| `tsc --noEmit -p .` (TypeScript 5.9.3 via `bun x -p typescript@5.9.3`) | **104 errors**: 71 × TS5097 (`.ts` import extension without `allowImportingTsExtensions`) and 33 semantic errors. |
| `tsc --noEmit -p . --allowImportingTsExtensions` (5.9.3) | **33 errors in 7 files**: TS2345 ×13, TS2352 ×7, TS2741 ×5, TS2322 ×3, TS2339 ×3, TS2304 ×1, TS2578 ×1. TypeScript 7.0.2 gave the same breakdown. Two source files have errors: `fleet-merge.ts`, and `pr-learning/cluster.ts` (`Cannot find name 'ClosureCause'`). The other five are test files. |
| `bun check --help` (1.3.1) | `error: Script not found "check"`. The command is **not available** in the pinned version. In Bun 1.4.5 it exists. |

### Working hypothesis (Phase 1) and how it held up

The starting hypothesis was that the Fleet project already follows most Bun conventions, and that the main gaps are documentation drift and a missing type-check gate. **The evidence supports this, with one correction.** There is a material type-safety gap: 33 semantic type errors that no current gate catches. ADR-019 says `bun build` verifies that "TypeScript is clean", but `bun build` does not check types (§ 2.1).

### Lineage

All Bun/TS guidance in this repository comes from ADR-019 (2026-05) and later Fleet amendments (ADR-032 through ADR-037). The repository docs do not cite Bun's documentation directly, with one exception: `scripts/fleet/setup.sh` links `bun.sh/docs/installation`. Guidance such as "Bun does not auto-load `.env`" therefore spread through the repository without an external check. It conflicts with [B-ENV] (§ 2.3). The Fleet layer and the Python layer were developed independently, so findings are not derived from each other.

---

## 2. Findings

### 2.1 Build is not a type check

- **[EXT]** "`bun build` checks types only when you pass `--check` … or `check: true` to `Bun.build`" [B-BUILD]. "Bun runs TypeScript files without checking their types" [B-TS].
- **[EXT]** `bun check` "reports the same errors as `tsc` from TypeScript 7" and "exits with code `1` if it finds an error" [B-CHECK]. **[OBSERVED]** It is absent from Bun 1.3.1.
- **[ADR]** ADR-019 § Consequences (`docs/decisions/ADR-019-fleet-jules-orchestration.md:130-132`) says to run `bun build fleet-plan.ts fleet-dispatch.ts fleet-merge.ts` "to verify TypeScript is clean". **This is incorrect according to [B-BUILD].**
- **[REPO]** No workflow or hook runs `tsc` or `bun check`. A grep of `.github/workflows/*.yml` and `.pre-commit-config.yaml` for `tsc|typecheck|bun check` finds nothing.
- **[OBSERVED]** There are 33 latent semantic type errors, two of them in production entrypoint code (`fleet-merge.ts:328`, `fleet-merge.ts:381`) and one in `pr-learning/cluster.ts:98`.

### 2.2 tsconfig differs from Bun's recommended config

| Option | Repo `scripts/fleet/tsconfig.json` | Bun recommended [B-TS] | Note |
|---|---|---|---|
| `target` / `module` | `ESNext` / `ESNext` | `ESNext` / `Preserve` | Low impact for a Bun-only runtime. |
| `moduleResolution` | `bundler` | `bundler` | Matches. |
| `strict` | `true` | `true` | Matches. |
| `types` | `["bun"]` | `["bun"]` | Matches. Required for TS ≥ 6, where `types` defaults to `[]` [B-TS6] [TS-TYPES]. |
| `allowImportingTsExtensions` | **absent** | `true` | 42 `.ts` files import with `.ts` extensions. Without this flag `tsc` emits TS5097 71 times. The flag is only allowed with `noEmit`/`emitDeclarationOnly` [TS-ATE]. |
| `noEmit` | **absent** (`outDir: "dist"` set) | `true` | `noEmit` lets TypeScript act purely as a type-checker [TS-NE]. Bun runs `.ts` directly, so `outDir` is unused. |
| `verbatimModuleSyntax` | absent | `true` | Avoids import elision ambiguity [TS-VMS]. Adopting it may need `import type` edits, so it is optional. |
| `skipLibCheck` | `true` | `true` | Matches. |

Source: [REPO] `scripts/fleet/tsconfig.json` (whole file, 13 lines).

### 2.3 `.env` handling: the repo's guidance conflicts with Bun's documented behavior

- **[REPO]** `.github/copilot-instructions.md:687` says "`bun` does not auto-load `.env` files". `scripts/fleet/README.md:34` says "Bun does **not** auto-load `.env` files".
- **[EXT]** "Bun reads your `.env` files automatically", with precedence `.env` < `.env.{NODE_ENV}` < `.env.local` (not loaded when `NODE_ENV=test`) [B-ENV]. `bun test` sets `NODE_ENV=test` unless already set [B-RT].
- **[OBSERVED, Bun 1.3.1]** A `.env` in the **current directory** was loaded by `bun -e`, `bun run`, and `bun test`. A `.env` in a **parent** directory was not loaded when run from a subdirectory.
- **Reconciliation (this report's interpretation, Medium confidence).** The repo guidance probably came from running Bun in `scripts/fleet/` while the key lived in the **repo-root** `.env`. That `.env` is not loaded from the subdirectory. The guidance is wrong as a general statement.
- **Risk.** `scripts/fleet/setup.sh` creates `scripts/fleet/.env` from `.env.example` and tells operators to put real `JULES_API_KEY`/`GITHUB_TOKEN` values in it. `bun test` run in `scripts/fleet/` will auto-load that file. **Tests can then receive live credentials**, which undermines deterministic tests and could cause live API mutations if a test ever reaches a non-mocked path.
- **[EXT]** Bun documents `--no-env-file` and `bunfig.toml` `env = false` to disable auto-loading [B-ENV] [B-BUNFIG]. **[OBSERVED]** Neither disabled loading in Bun **1.3.1** in this probe. Both worked in Bun 1.4.5. A fix must either upgrade the pin or neutralize `.env` explicitly, for example with a test preload that deletes `JULES_API_KEY`/`GITHUB_TOKEN`, or by moving the local `.env` outside `scripts/fleet/`.

### 2.4 Dependency reproducibility and supply chain

- **[REPO]** `scripts/fleet/bun.lock` is committed and uses the text format (`"lockfileVersion": 1`). [EXT] The lockfile "should be committed" [B-LOCK].
- **[REPO]** Every workflow runs plain `bun install`. Examples: `copilot-setup-steps.yml:44`, `fleet-plan.yml:60`, `fleet-merge.yml:190,297`, `jules-persona-learning.yml:172,249`.
- **[EXT]** "Bun does not enable `--frozen-lockfile` automatically in CI; pass the flag or use `bun ci`". With the flag, "if your `package.json` disagrees with `bun.lock`, Bun exits with an error" [B-INSTALL]. **[OBSERVED]** `--frozen-lockfile` succeeds today on 1.3.1.
- **[EXT]** Bun does not run dependency lifecycle scripts by default, except for an allow-list via `trustedDependencies` plus a curated default list [B-LIFE]. **[REPO]** `package.json` declares no `trustedDependencies`.
- **[EXT]** `--minimum-release-age <seconds>` filters out package versions published more recently than the threshold [B-INSTALL]. **[OBSERVED]** It exists in 1.3.1. `bun audit` also exists in 1.3.1. A `bunfig.toml` security scanner hook exists [B-SCAN]. Its 1.3.1 availability was **not verified**.
- **[REPO]** Dependencies use caret ranges: `@google/jules-sdk ^0.1.0`, `octokit ^4.1.0`, `find-up ^7.0.0`, `@types/bun ^1.2.0`. The lockfile resolves them exactly. There is no `typescript` devDependency.
- **[REPO]** `oven-sh/setup-bun` is SHA-pinned (`0c5077e5…`) and `bun-version: "1.3.1"` is repeated in **10** workflow steps across 8 workflow files. **[EXT]** `setup-bun` can read the version from `package.json` `packageManager`/`engines.bun`, or from `bun-version-file` (`.bun-version`, `.tool-versions`, `package.json`) [SETUP]. The repo has no single source of truth for the Bun version.
- **[REPO]** `scripts/fleet/**` is **not** in `SENSITIVE_PATHS` (`scripts/kb/contracts.py:115-129`) or `.github/CODEOWNERS`. Yet `fleet-dispatch.ts` runs with the `fleet-orchestrator` App token (ADR-036): the "Dispatch task sessions" step in `.github/workflows/fleet-dispatch-after-merge.yml:323-355` passes `steps.app-token.outputs.token` as `GITHUB_TOKEN` to `bun fleet-dispatch.ts`. No workflow runs `fleet-merge.ts`; it is only built in `copilot-setup-steps.yml:57`, and `package.json`/`bun.lock` choose what code those privileged steps run. Counter-example: `.github/workflows/` *is* sensitive, so workflow-level secret wiring is protected.

### 2.5 Test runner state

- **[REPO]** 39 `*.test.ts` files sit next to their sources (top-level, `github/`, `pr-learning/`). All 39 import from `"bun:test"`. 17 `mock(` calls; `mock.module` is not used anywhere. 50 `process.env` references in tests.
- **[EXT]** `bun test` discovers `*.test.*`, `*_test.*`, `*.spec.*` recursively and skips `node_modules` [B-DISC]. It sets `TZ=Etc/UTC` and has a 5000 ms default per-test timeout [B-RT].
- **[EXT]** `mock.module()` overrides a module "even if it has already been imported". Mocks made by a `--preload` script are shared across files unless you use `--isolate` [B-MOCK]. **[OBSERVED]** `--isolate` is not listed in `bun test --help` for 1.3.1.
- **[EXT]** Setting `coverageThreshold` makes `bun test --coverage` exit non-zero below the threshold, but only with the `text` reporter outside `--parallel` [B-COV].
- **[REPO]** The only PR-time gate that runs `bun test` is `copilot-setup-steps.yml:51-53` (`bun test --bail`). It is triggered by `pull_request` path `scripts/fleet/**`. That workflow's main purpose is provisioning the Copilot coding-agent environment, so it is not an obvious test owner. Whether it is a *required* status check could not be verified: the branch-protection API returned HTTP 403 for this token.
- **[REPO]** Python coverage of Fleet is **workflow-level only**: 11 `tests/kb/` files match `fleet|jules` (10 test modules plus `fleet_dispatch_harness.py`), and they assert YAML/step contracts. `scripts/fleet/README.md:154` and `docs/architecture.md` § Fleet orchestration correctly say Fleet is "not covered by `pytest`". But `README.md` § Build verification (lines 156-162) names only `bun build` and never mentions `bun test`.
- **[REPO]** Hermeticity issues (§ 4 G5): `fleet-plan-dispatch-preflight.test.ts:26,47,69`, `fleet-merge-preflight.test.ts:27,50`, and `preMergeSanityCheck.test.ts:114,192` spawn `"bun"` from `PATH` (3 files), while `env.test.ts:29` uses `process.execPath` (counter-example, already hermetic). The `preMergeSanityCheck.test.ts` git fixtures inherit ambient `GIT_CONFIG_*`, so commit signing can make them fail.

### 2.6 Documentation drift (build command)

| Location | Command shown |
|---|---|
| `.github/copilot-instructions.md` § Build | `bun build --target bun fleet-plan.ts fleet-dispatch.ts fleet-merge.ts --outdir dist` (3 entrypoints) |
| `ADR-019:131-132` | `bun build fleet-plan.ts fleet-dispatch.ts fleet-merge.ts` (no `--target`) |
| `scripts/fleet/README.md:159` | 5 entrypoints, including `fleet-analyze.ts` and `fleet-submit-prs.ts` |
| `copilot-setup-steps.yml:57` | 3 entrypoints, `--outdir ${{ runner.temp }}/fleet-check` |
| `package.json` `scripts` | `analyze`, `plan`, `dispatch`, `merge` only. No `test`, `build`, or `typecheck` script. |

None of these entrypoint lists covers every CLI: `archive-stale-sessions.ts`, `jules-account-probe.ts`, `pr-learning/*-cli.ts`, and `preMergeSanityCheck.ts` are executed by workflows or prompts but never built in any gate. `bun test` does import most of them.

---

## 3. Answers to the issue questions

### Q1 — When to use TypeScript/Bun instead of Python

**[ADR]** ADR-007 § Approved post-MVP package surfaces (`:108-109`) and ADR-020 § Approved package families (`:72`) approve `scripts/fleet/**` only. ADR-019 § Technology choice (`:71-80`) justifies it by the Jules SDK being a JS/TS package. ADR-022 Tier 1 (`:47-50`, `:72`) says AFK repository writes are "Python scripts".

**[PROPOSAL] Decision boundary.** Use TypeScript/Bun **only** when all three of these hold:
1. The primary dependency is a JS/TS-only SDK with no maintained Python equivalent. Today that is `@google/jules-sdk`.
2. The surface has no governed local repository writes (`wiki/**`, `raw/**`, `schema/**`, governance locks). It may only cause external side effects (Jules/GitHub APIs) or write declared non-governed artifacts (`.fleet/<date>/*.json`, `$GITHUB_OUTPUT`, runner temp).
3. It lives under an approved TS package family, today only `scripts/fleet/**`, with its own AGENTS.md matrix row.

Everything else stays in Python, including validators, hooks, KB writers, and reporting. `pr-learning/propose.ts` already writes `.jules/*.md` **through the GitHub API, not the local filesystem** (ADR-037). That fits condition 2 and is the model for any future TS writer.

### Q2 — Canonical test runner and `bun:test` conventions

**[PROPOSAL]** `bun test`, run from `scripts/fleet/`, is the sole canonical runner for TypeScript. Conventions:
- Name files `*.test.ts` and colocate them with the source module. This matches all 39 current files. Do not add `*.spec.ts` or `*_test.ts`, even though Bun discovers them [B-DISC]. One pattern keeps reviews predictable.
- Import from `"bun:test"` only. No Jest/Vitest packages.
- Inject dependencies (client objects passed in) in preference to `mock.module`. That matches current practice: no file uses `mock.module`. If `mock.module` is used, call it at file top level and do not put it in a `--preload`, because preload mocks leak across files without `--isolate` [B-MOCK], and 1.3.1 lacks `--isolate`.
- Spawn Bun subprocesses with `process.execPath`, never `"bun"` from `PATH`. Follow the existing `env.test.ts:29` pattern.
- Git fixtures must set `-c commit.gpgsign=false` plus `user.name`/`user.email`, and should clear `GIT_CONFIG_*` in the child env.
- Tests must never read real credentials. Set dummy `JULES_API_KEY`/`GITHUB_TOKEN` explicitly and never depend on `.env` (§ 2.3).
- Rely on Bun's UTC default [B-RT]. Use fake clocks or injected `now` for age logic, as archive/strike logic already does.
- CI flags: `bun test --bail` is acceptable. Add `--randomize` periodically. The suite passes it today ([OBSERVED]), so random ordering is a cheap order-dependence guard.
- Coverage: report it (81 % funcs / 76 % lines today) but **do not** add a `coverageThreshold` gate until a baseline ratchet is agreed, in the style of ADR-029.

### Q3 — Required scripts, version pinning, lockfile, tsconfig, commands

**[PROPOSAL]**

| Item | Recommendation | Basis |
|---|---|---|
| `package.json` scripts | Add `"test": "bun test"`, `"typecheck": "bunx tsc --noEmit"` (or `"bun check"` once the pin is ≥ a version that ships it), and `"build:verify"`, which builds **every** CLI entrypoint to a temp outdir. | § 2.1, § 2.6 |
| TypeScript version | Add `typescript` as an exact-pinned devDependency so `tsc` runs from the lockfile and not from an ad hoc `bunx` download. | [B-CHECK] advises installing the TS version `bun check` matches, so the editor and checker agree. |
| Bun version | Use one source of truth. Prefer `package.json` `"packageManager": "bun@<x.y.z>"` with `setup-bun`'s `bun-version-file: scripts/fleet/package.json`. Alternative: a `.bun-version` file. | [SETUP]. It removes the 10 duplicated `bun-version` literals. |
| Lockfile | Commit `bun.lock` (already done). **All CI installs use `bun install --frozen-lockfile`.** | [B-LOCK] [B-INSTALL] |
| tsconfig | Add `"noEmit": true` and `"allowImportingTsExtensions": true`. Drop `outDir`. Consider `verbatimModuleSyntax`. | § 2.2, [B-TS] [TS-ATE] [TS-NE] |
| Canonical local check | `cd scripts/fleet && bun install --frozen-lockfile && bun run typecheck && bun test && bun run build:verify` | — |

The type-check gate cannot be turned on until the 33 existing errors are fixed. That needs a separate implementation issue (§ 7).

### Q4 — Collaboration conventions

**[PROPOSAL]**
- **Narrow boundaries.** `scripts/fleet/**` must never import from or write to Python surfaces. Shared logic goes in `github/*.ts` helpers. This already holds: `github/` has 14 non-test helper modules, 12 with colocated tests.
- **Deterministic tests.** No network, no real credentials, hermetic git and Bun subprocesses (§ Q2).
- **Explicit fixtures and mocks.** Use injected clients. Fixture repos live under OS temp dirs created by the test and cleaned up in `afterEach`.
- **Safe env handling.** All runtime env reads go through `env.ts`, which already validates `FLEET_BASE_BRANCH`, `FLEET_PENDING_DATE`, and `FLEET_MAX_RETRIES` with fail-closed tests. Fix the `.env` guidance (§ 2.3).
- **Reproducible CI.** Frozen lockfile, a single Bun pin, a SHA-pinned `setup-bun`, and a dedicated test/type-check job (§ Q6).
- **Ownership and docs.** Add `scripts/fleet/**` to CODEOWNERS (advisory). Put Bun conventions in one Locality-1 instruction file (§ Q7 and ADR-028). Add a short `scripts/fleet/CONTEXT.md` (ADR-018) for vocabulary only.

### Q5 — Integration with pytest

**[PROPOSAL]** Two runners, two owners, no implied coverage:
- `pytest` owns Python code **and** Fleet **workflow YAML contracts**. That covers the existing 10 `tests/kb/test_*fleet*|*jules*` modules.
- `bun test` owns Fleet **TypeScript behavior**.
- A Fleet PR is green only if both the Python CI and the Bun job pass. Neither runner shells out to the other. Do **not** wrap `bun test` in a pytest test: that would make "pytest passed" imply TS coverage, which is the confusion the repo instructions warn about.
- ADR-029's unittest ratchet (`scripts/hooks/check_test_framework.py`) is scoped to `tests/**/*.py` and should stay that way. A `bun:test`-only rule can be enforced by the type-check plus a simple grep check if needed.

### Q6 — Bun/TS-specific security, supply-chain, and CI considerations

**[PROPOSAL]**
1. **Frozen installs.** Use `--frozen-lockfile` everywhere (§ 2.4).
2. **Lifecycle scripts.** Keep `trustedDependencies` empty. Bun's default-deny of dependency lifecycle scripts [B-LIFE] is a real advantage over npm, so document it as an invariant: adding to `trustedDependencies` needs review.
3. **Release-age gate.** Consider `bun install --minimum-release-age 259200` (3 days) for **dependency-update PRs**, not routine CI. It exists in 1.3.1. Note that it needs network metadata.
4. **Audit.** Run `bun audit` (exists in 1.3.1) in a non-blocking scheduled or PR job first.
5. **Secret scoping.** Install and test steps must not receive `JULES_API_KEY`, `GITHUB_TOKEN`, or `FLEET_APP_*`. Today secrets are step-scoped to run steps (ADR-036 § step-scoped `env:`), which is correct. Keep `bun install` free of secret env, because Bun also loads env for install and lifecycle scripts [B-ENV].
6. **Sensitive paths.** Add `scripts/fleet/package.json` and `scripts/fleet/bun.lock` (at least) to `SENSITIVE_PATHS` and CODEOWNERS. Dependency changes there run under privileged App tokens. This is an ADR-036 amendment, not just a config change.
7. **CI ownership.** Move `bun test` out of `copilot-setup-steps.yml` into a dedicated read-only PR workflow (for example `fleet-ci.yml`, `permissions: contents: read`, path filter `scripts/fleet/**`). It would run install-frozen, type-check, test, and build-verify, and could be made a required check. This preserves ADR-004's CI-1/2/3 split, because it is diagnostics-only like CI-2.

### Q7 — ADR disposition

**[PROPOSAL] Create a new ADR**, "TypeScript/Bun runtime and test conventions" (next free number, ADR-038 at the time of writing). Also make **narrow in-place amendments** to ADR-019 and ADR-020 that point to it. Rationale:
- The conventions cover tests, type-checking, CI ownership, supply chain, and boundaries. They span ADR-004/016/020/029/036, not just Fleet orchestration semantics. Putting them in ADR-019, which already has four amendments, would bury them.
- ADR-019 has a factual error (`bun build` = type-clean). Under the repo's ADR evolution pattern, fixing a semantic claim is an **amendment-in-place**.
- ADR-020 criterion 4 ("test file under `tests/kb/**`") is Python-specific and cannot be met as written by a TS family. That also needs an amendment.

**Required ADR text changes:**

| ADR | Section | Change |
|---|---|---|
| ADR-019 | § Technology choice (`:71-80`), § Consequences (`:130-132`) | Amend in place. Replace "verify TypeScript is clean" with a reference to the new ADR's type-check and test gates. Status → `Accepted — amended in-place: build ≠ type-check; conventions delegated to ADR-038`. Update the `docs/decisions/README.md` status cell in the same commit. |
| ADR-020 | § Approval criteria, criterion 4 (`:52-55`) | Amend in place. For non-Python families, the "tests exist" criterion is met by the family's canonical runner (for TS, `bun test` colocated `*.test.ts`) **plus** `tests/kb/**` workflow-contract tests for any workflow that invokes it. |
| ADR-007 | — | No amendment. Its § Approved post-MVP package surfaces already lists `scripts/fleet/**` by ADR-019 reference. |
| ADR-029 | — | No amendment. Add one cross-reference sentence in the new ADR: ADR-029 governs `tests/**/*.py` only. |

**Outline of the proposed new ADR:**
- **Context.** Current facts from § 2: 39 test files, 558 tests, no type-check gate, 33 latent errors, `.env` drift, unfrozen installs, Bun 1.3.1 pin repeated 10 times.
- **Decision.** (1) Python/TS decision boundary (Q1). (2) `bun test` is canonical, with the conventions in Q2. (3) Required `package.json` scripts, pinned `typescript`, `noEmit` and `allowImportingTsExtensions` tsconfig. (4) Single Bun version source. (5) `--frozen-lockfile` everywhere. (6) Dedicated read-only `fleet-ci` workflow owning install, type-check, test, and build. (7) Supply-chain rules (empty `trustedDependencies`, audit, release-age for dependency PRs). (8) Sensitive-path additions. (9) Instruction placement (Locality 1).
- **Consequences.** The type-check gate blocks until the 33 errors are fixed. One more CI job per Fleet PR. Bun upgrades become a single-line change. `.env` behavior is documented correctly.
- **Migration.** Ordered steps: (a) fix the type errors and tsconfig; (b) add the scripts, the `typescript` dep, and the version source; (c) add `fleet-ci.yml` as non-required; (d) make it required after 5 green runs; (e) remove `bun test` from `copilot-setup-steps.yml`, or keep it as a smoke test; (f) fix the docs.
- **Rollback.** Each step is one revertable PR. The CI job can go back to non-required without code changes. The tsconfig flags only affect `tsc`, never Bun runtime behavior.

---

## 4. Gap analysis (current state vs recommended conventions)

| # | Gap | Current state [REPO/OBSERVED] | Recommended [PROPOSAL] | Severity |
|---|---|---|---|---|
| G1 | No type-check gate | `bun build` only; 33 semantic errors, 2 in `fleet-merge.ts` | `tsc --noEmit` (pinned TS) or `bun check` after a Bun upgrade, in CI | High |
| G2 | ADR-019 claims build verifies types | ADR-019:130-132 | Amend ADR-019 | Medium |
| G3 | `.env` guidance is wrong, and tests may load live creds | copilot-instructions:687, README:34; `setup.sh` creates `scripts/fleet/.env` | Correct the docs; neutralize env in tests | High |
| G4 | Installs are not frozen | Plain `bun install` in every workflow | `--frozen-lockfile` | Medium |
| G5 | Non-hermetic tests | `"bun"` from `PATH` (3 files); git fixtures inherit `GIT_CONFIG_*` | `process.execPath`; `-c commit.gpgsign=false`; clean child env | Medium |
| G6 | Test gate lives in an agent-provisioning workflow | `copilot-setup-steps.yml:51-53` | Dedicated `fleet-ci.yml` | Medium |
| G7 | Bun version duplicated 10× | `bun-version: "1.3.1"` per step | `packageManager` + `bun-version-file` | Low |
| G8 | Missing `package.json` scripts | No `test`/`typecheck`/`build` | Add them | Low |
| G9 | Build-command drift across 4 docs; some CLIs never built | § 2.6 | One `build:verify` script; docs reference it | Low |
| G10 | Fleet dependency files not sensitive | Not in `SENSITIVE_PATHS`/CODEOWNERS | Add `package.json` and `bun.lock` | Medium |
| G11 | tsconfig differs from Bun's recommended config | No `noEmit`/`allowImportingTsExtensions` | Align (§ 2.2) | Low (prerequisite for G1) |
| G12 | ADR-020 criterion 4 is Python-only | `tests/kb/**` | Amend for non-Python families | Low |
| G13 | No Bun testing guidance in Locality-1 instructions | `fleet-operations.instructions.md` is a runbook only; it has no `bun test`, build, or type-check section | Add a "Development conventions" section (§ 7) | Low |

Features the repo **already** has (checked under error type #7, "recommending existing features"): committed text lockfile; SHA-pinned `setup-bun`; strict mode; `types: ["bun"]` for TS ≥ 6; colocated `bun:test` tests; validated env module (`env.ts`); dry-run-default `--apply` gating in `archive-stale-sessions.ts`; step-scoped secrets; no `trustedDependencies`.

---

## 5. ADR interaction matrix

Legend for **Risk**: conflict risk if the proposed conventions are adopted. **Action**: None / Cross-ref (mention in new ADR) / Amend.

### 5.1 Direct runtime, package, and test governance

| ADR | Finding | Risk | Action |
|---|---|---|---|
| ADR-007 | `scripts/fleet/**` is approved by reference to ADR-019 (`:108-109`). The Python authoritative-runtime rule covers `scripts/kb/**` entrypoints only (`:112-115`). That is enough as a packaging rule, but it has no TS runtime contract. | Low | Cross-ref only. The new ADR supplies the runtime contract. |
| ADR-019 | The rationale (JS-only Jules SDK, isolated package) still holds: `@google/jules-sdk ^0.1.0` is the primary dependency. The claim that build verifies type cleanliness is wrong (§ 2.1). Package isolation holds: no imports from Python. | Medium | **Amend** § Technology choice and § Consequences. |
| ADR-020 | Criteria 1–3 and 5 apply as written. Criterion 4 cannot be met by a TS family (§ Q7). The new ADR must also list what a *future* TS family needs: JS-only SDK justification, matrix row, `bun test` + `tests/kb` workflow tests, and named CI owner. | Medium | **Amend** criterion 4. |
| ADR-029 | The pytest ratchet and hook are scoped to `tests/**/*.py`. They do not reach `bun:test`. Naming, mocking, and coverage rules for TS belong in the new ADR. A TS coverage ratchet, if ever wanted, should copy ADR-029's ratchet pattern rather than extend ADR-029. | Low | Cross-ref. |

### 5.2 CI, trust, permissions, and concurrency

| ADR | Finding | Risk | Action |
|---|---|---|---|
| ADR-004 | Bun type-check/test/build is read-only diagnostics, matching CI-2's trust class. A separate `fleet-ci.yml` with `contents: read` keeps CI-1/2/3 trust boundaries unchanged. Fleet workflows that mutate state (plan/dispatch/merge) are outside CI-1..6 and governed by ADR-019/036. | Low | Cross-ref. The new ADR names `fleet-ci.yml` as owner, not a CI-n lane. |
| ADR-005 | Fleet has no local repository lock: grep finds no `flock`, `.lock`, or `kb_write` in `scripts/fleet/**/*.ts`. Local writes are non-governed artifacts (`.fleet/<date>/sessions.json` via `Bun.write`, `$GITHUB_OUTPUT`, runner temp). Coordination is workflow `concurrency.group` (ADR-033/037). | Low | Cross-ref. Rule: any future TS write to governed paths must go through a Python writer or the GitHub API, never a TS reimplementation of locks. |
| ADR-015 | CI-4/CI-5 patterns (environment approval, artifact handoff) already appear in Fleet: the `jules-archive-approval` environment, and the digest-bound artifact in `jules-persona-learning.yml` (ADR-037). The only Bun-specific concern is keeping secrets out of `bun install` steps. | Low | None, beyond the § Q6 rule. |
| ADR-016 | The hook model is Python-only, and cloud agents bypass local hooks (`:87-88`), so CI is the authoritative gate. Adding a Bun type-check to pre-commit would require Bun on every contributor machine. | Low | None. Keep TS gates in CI. Optionally add a `language: system` pre-commit hook that is skipped when Bun is absent (later decision). |
| ADR-025 | The runtime-budget registry lists CI-2/3/5/6 stage IDs only. Fleet stages have no budgets. The Bun suite runs in about 1.5 s ([OBSERVED]), so a budget adds little value. | Low | None now. Revisit if `fleet-ci` exceeds a few minutes. |
| ADR-027 | The infra-revalidation trigger applies to CI-3 synthesis paths only. TS changes do not affect CI-3 synthesis inputs. | None | None. |
| ADR-030 | It applies to Python optional-surface CLIs (`--approval` → `--apply`). In Fleet, `archive-stale-sessions.ts` already uses dry-run default + `--apply`. `fleet-submit-prs.ts` is **inverted**: mutating by default with `--dry-run` opt-out (`fleet-submit-prs.ts:24-27`). It is workflow-invoked, not an operator CLI. | Low | Cross-ref. The new ADR should state that `--apply` is the *preferred* TS spelling for new operator-facing mutating CLIs. Do not retrofit workflow-only entrypoints without a separate issue. |
| ADR-031 | PID lock metadata applies only to ADR-005 lock files. Fleet holds none. | None | None. |

### 5.3 Agent, human, and automation collaboration

| ADR | Finding | Risk | Action |
|---|---|---|---|
| ADR-008 | It grants narrow framework-path writes to two Python scripts. TS file edits by agents are ordinary code PRs, not governed writes. The new sensitive-path additions (G10) give the extra review signal. | Low | None. G10 covers it. |
| ADR-014 | Scope is wiki curation only (§ 1). Development-workflow classification is explicitly deferred. Fleet automation is therefore outside ADR-014. Human gates come from ADR-019/033/036 (planning PR review, environments). | Low | None. Note the deferral in the new ADR. |
| ADR-017 | TS development is `dev-support` work (code-reviewer, test-engineer, framework-engineer). No `kb-workflow` persona touches Fleet. | None | None. |
| ADR-018 | There is no `scripts/fleet/CONTEXT.md`. Root `CONTEXT.md:69` has a one-line entry. Candidate terms: planning artifact, pending session, strike, soft-warn, `bun:test`, frozen lockfile. | Low | Follow-up (optional): add `scripts/fleet/CONTEXT.md`. |
| ADR-022 | Tier 1 AFK writes are "Python scripts" (`:47-50`). Fleet makes no Tier-1 repository writes: its effects are external API mutations and PRs that re-enter normal CI. So it does not conflict, but the new ADR should state that TS is not a Tier-1 executor. | Low | Cross-ref. |
| ADR-028 | Bun conventions should live at **Locality 1**: `.github/instructions/fleet-operations.instructions.md` (`applyTo: scripts/fleet/**`). Locality 4 (`copilot-instructions.md`) should keep only the existing two-runtime warning and *drop* the incorrect `.env` claim. This is a net reduction in always-on text. | Low | Follow-up doc edits (§ 7). |
| ADR-037 | Memory proposals are limited to `.jules/bolt.md`/`.jules/sentinel.md`, with validators in TS (`proposal-validator.ts`, `memory-validator.ts`) covered by `bun test`. Bun/TS lessons may enter Jules memory through the same evidence gates. No Bun-specific validation is needed beyond the type-check/test gate on those validators. | Low | None. G1 strengthens it. |

### 5.4 Fleet-specific operational and security decisions

| ADR | Finding | Risk | Action |
|---|---|---|---|
| ADR-032 | Soft-warn exit 0 for quota saturation is covered by `bun:test` (`github/mutation-diagnostics.test.ts`, `fleet-entrypoint-fatal.test.ts`, `fleet-submit-prs.test.ts`). | None | None. Conventions keep these tests canonical. |
| ADR-033 | Label transitions and strike accounting are covered in `fleet-dispatch.test.ts` and `fleet-merge.test.ts` (`in-progress`, `awaiting-feedback`, strikes). | None | None. |
| ADR-034 | No-notification is a workflow and annotation concern. TS emits the soft-warn result (`_fleet_output.ts`). | None | None. |
| ADR-035 | Fleet stays Jules-first. Choosing TS/Bun does not block a future provider abstraction, but the Q1 rule ties TS to "JS-only SDK". A non-JS provider would point to Python. | Low | Cross-ref: the decision boundary is per-dependency, not "all fleet code is TS". |
| ADR-036 | App-token credential handling and step-scoped secrets are already in place. **Gap G10**: `scripts/fleet/package.json`/`bun.lock` decide what code runs with `FLEET_APP_*`, but they are not sensitive paths. App-token tests are Python workflow tests (`tests/kb/test_fleet_dispatch_app_token_diagnostics.py`). No `bun:test` references `FLEET_APP`, which is correct because tokens are workflow-scoped. | Medium | **Amend** ADR-036's sensitive-path list (or record it in the new ADR) to add the Fleet dependency manifests. |

### 5.5 Adjacent contracts (non-interference)

Verified by grep: no `scripts/fleet/**/*.ts` non-test source contains a `wiki/`, `raw/`, or `schema/` path literal, except doc-comment references to `schema/jules-*-contract.md`. Local writes are limited to `.fleet/<date>/sessions.json`, `$GITHUB_OUTPUT`, and caller-specified artifact paths.

| ADR | Non-interference constraint / rationale |
|---|---|
| ADR-001 Persistent wiki architecture | Fleet never writes `wiki/**`. Its PRs re-enter normal CI. No change. |
| ADR-002 Frontmatter & SourceRef | Fleet produces no wiki pages or SourceRefs. No change. |
| ADR-003 Policy-gated query persistence | No query persistence in TS. No change. |
| ADR-006 Authoritative source boundary | Fleet does not read or write `raw/**`. Constraint: TS must never become a source-ingest path. |
| ADR-009 Canonical identity & anchors | No redirects or anchors are written. No change. |
| ADR-010 Source-conversion compliance | Conversion stays Python (`scripts/ingest/**`). No change. |
| ADR-012 GitHub source monitoring | Separate Python family and separate App (`GH_APP_*`). Constraint: Fleet must not reuse the read-only `kb-source-monitor` App (already stated in ADR-036). |
| ADR-013 Rejected-source registry | No `raw/rejected/` access. No change. |
| ADR-021 Google Drive monitoring | Separate Python family. No change. |
| ADR-023 Batch query persistence | No change. |
| ADR-024 Synthesis-curator handoff | CI-3 synthesis is Python plus GitHub Models. Fleet does not produce synthesis bundles. No change. |
| ADR-026 Checkpoint registry | Fleet never touches `raw/wiki-processing/**` or its lock. No change. |

---

## 6. Contributor checklist for `scripts/fleet/` (humans and agents)

This is a **[PROPOSAL]**. Items marked † are true today. The others depend on follow-up adoption.

1. † Work inside `scripts/fleet/`. Never import from or write to Python surfaces or governed paths.
2. Install with `bun install --frozen-lockfile`. If you change dependencies, commit `package.json` and `bun.lock` together and say why in the PR.
3. † Do not add `trustedDependencies` without explicit review.
4. Run `bun run typecheck`. It must report zero errors (blocked on G1).
5. † Run `bun test`. Add or update colocated `*.test.ts` using `bun:test` only.
6. † Tests use injected clients and dummy credentials. No network, no `.env` reliance, and use `process.execPath` for subprocesses.
7. Run `bun run build:verify`, or today: `bun build --target bun <entrypoints> --outdir <tmp>`.
8. † For Fleet workflow YAML changes, also run `python3 -m pytest tests/kb -k "fleet or jules"`. pytest does **not** cover TS, and `bun test` does **not** cover YAML.
9. † Read env only through `env.ts` validators. Fail closed on invalid values.
10. † For new mutating operator CLIs, default to dry-run and require `--apply`.
11. † Keep secrets step-scoped and never on install or test steps.
12. † Update the `AGENTS.md` write-surface matrix row for any new or changed executable surface.
13. † Update `scripts/fleet/README.md` and the relevant ADR in the same PR when behavior changes.

---

## 7. Follow-up recommendations (not implemented)

None of these are filed as GitHub issues in this PR. They are proposed for triage after this research is reviewed (issue #562 § Deliverables 7).

| # | Proposed follow-up | Type | Target files | Depends on |
|---|---|---|---|---|
| F1 | Fix the 33 `tsc` errors and align the tsconfig (`noEmit`, `allowImportingTsExtensions`, drop `outDir`) | implementation | `scripts/fleet/tsconfig.json`, `fleet-merge.ts`, `pr-learning/cluster.ts`, 5 test files | — |
| F2 | Add `test`/`typecheck`/`build:verify` scripts and an exact-pinned `typescript` devDependency | implementation | `scripts/fleet/package.json`, `bun.lock` | F1 |
| F3 | Add a dedicated read-only `fleet-ci.yml` (frozen install, type-check, test, build). Add a runbook row. Later make it required. | CI | `.github/workflows/fleet-ci.yml`, `docs/mvp-runbook.md`, `tests/kb` workflow test | F2 |
| F4 | Use `--frozen-lockfile` in all Fleet workflows | CI | 8 workflow files listed in § 2.4 | — |
| F5 | Single Bun version source (`packageManager` + `bun-version-file`); evaluate a Bun upgrade (gains `bun check`, working `--no-env-file`) | CI | `scripts/fleet/package.json`, workflows | F4 |
| F6 | Make tests hermetic: `process.execPath`, git fixture config isolation, dummy-credential env guard | tests | `fleet-plan-dispatch-preflight.test.ts`, `fleet-merge-preflight.test.ts`, `preMergeSanityCheck.test.ts` | — |
| F7 | Correct the `.env` guidance and document the `scripts/fleet/.env` test-leak risk | docs | `.github/copilot-instructions.md` (§ Jules SDK `.env` loading — **remove/replace** the incorrect claim; net-negative Locality-4 edit), `scripts/fleet/README.md:34` | — |
| F8 | Add `scripts/fleet/package.json` and `bun.lock` to `SENSITIVE_PATHS` and CODEOWNERS; amend ADR-036 | security / ADR | `scripts/kb/contracts.py`, `.github/CODEOWNERS`, `CONTEXT.md`, `tests/kb/test_codeowners_completeness.py`, ADR-036 | — |
| F9 | New ADR "TypeScript/Bun runtime and test conventions" plus ADR-019/ADR-020 in-place amendments (§ Q7) | ADR | `docs/decisions/ADR-038-*.md`, ADR-019, ADR-020, `docs/decisions/README.md` | Review of this report |
| F10 | Add a "Development conventions" section (the § 6 checklist and § Q2 test rules) | instructions | **`.github/instructions/fleet-operations.instructions.md`** (Locality 1, `applyTo: scripts/fleet/**`) — not edited here | F9 |
| F11 | Unify the build command in docs to reference `bun run build:verify` | docs | `.github/copilot-instructions.md` § Build, `scripts/fleet/README.md` § Build verification, `docs/architecture.md` | F2 |
| F12 | Optional: `bun audit` (non-blocking) and a release-age policy for dependency PRs | supply chain | `fleet-ci.yml` | F3 |
| F13 | Optional: `scripts/fleet/CONTEXT.md` vocabulary page (ADR-018) | docs | new file | — |

**Instruction placement.** Per ADR-028, F10 belongs in `.github/instructions/fleet-operations.instructions.md`. F7 and F11 change existing Locality-4 text in `.github/copilot-instructions.md` and should be net-zero or net-negative.

---

## 8. Confidence table

| Claim | Confidence | Basis |
|---|---|---|
| `bun build` does not type-check; ADR-019 is wrong on this point | Very High | [B-BUILD], [B-TS]; 33 errors observed with a passing build |
| 33 semantic type errors exist (TS 5.9.3 and 7.0.2 agree) | Very High | Observed twice with two TS versions |
| Bun auto-loads `.env` from cwd; repo guidance is wrong | Very High | [B-ENV] plus observed on 1.3.1 |
| `--no-env-file` / `env = false` do not work on 1.3.1 | Medium | One probe each; may depend on invocation form |
| `scripts/fleet/.env` could leak real creds into `bun test` | High | Follows from setup.sh, B-ENV, and the observed test probe; not seen in an incident |
| CI installs are not frozen | Very High | Workflow grep |
| `bun check` / `--isolate` are unavailable in 1.3.1 | High | `--help` output on the 1.3.1 binary |
| `copilot-setup-steps.yml` is the only PR `bun test` gate | High | Workflow grep. Required-check status unverified (403). |
| A new ADR beats amending ADR-019 alone | Medium | Analytical judgment (this report's framing) |
| Fleet does not interfere with adjacent ADR contracts | High | Path-literal and write-call grep; no counter-example found |

## 9. Counter-examples found (Phase 4)

- "Tests spawn `bun` from PATH": `env.test.ts:29` already uses `process.execPath`.
- "Fleet has no `--apply` convention": `archive-stale-sessions.ts` follows it. `fleet-submit-prs.ts` is the inverted exception.
- "Fleet secrets are exposed to install": no. Secrets are step-scoped on run steps in every inspected workflow.
- "pytest does not touch Fleet": it does, at the workflow-YAML level (10 modules). Only TS behavior is outside pytest.
- "Bun docs at `main` apply to the repo": several features (`bun check`, `--isolate`, working `--no-env-file`) are not in pinned 1.3.1.

## 10. Limitations and omissions (Phase 5)

- Whether branch protection makes `copilot-setup-steps` a required check is **unverified** (API 403).
- `bun audit` and `--minimum-release-age` were confirmed present on 1.3.1 but **not run**. Their findings and network behavior are not assessed.
- The availability of the Security Scanner API in 1.3.1 was not verified.
- `scripts/fleet/prompts/*.ts` and every workflow step were not reviewed line by line. The review covered install, test, and build steps plus secret placement.
- This report characterizes, but does not reproduce, the original observation behind the "Bun does not auto-load `.env`" guidance.
