/**
 * Hermetic environment helpers for fleet bun tests (#819).
 *
 * Tests that spawn `git` or `bun` must not depend on host git config
 * (e.g. `commit.gpgsign=true`), host PATH, or real credentials. Build child
 * process environments with {@link hermeticEnv} and spawn Bun through
 * {@link BUN_EXECUTABLE}.
 */

export type EnvRecord = Record<string, string>;

/** Bun binary running the current test process (never `bun` from PATH). */
export const BUN_EXECUTABLE: string = process.execPath;

export const DUMMY_CREDENTIALS: Readonly<EnvRecord> = Object.freeze({
  JULES_API_KEY: "hermetic-test-jules-api-key", // pragma: allowlist secret
  GITHUB_TOKEN: "hermetic-test-github-token", // pragma: allowlist secret
  GH_TOKEN: "hermetic-test-gh-token", // pragma: allowlist secret
});

/**
 * Env names treated as credentials. Inherited matches are blanked (or set
 * to a {@link DUMMY_CREDENTIALS} value) so tests never see host secrets.
 */
export const SECRET_ENV_NAME_PATTERN: RegExp = /(TOKEN|KEY|SECRET|PRIVATE)/i;

const GIT_CONFIG_OVERRIDES: ReadonlyArray<readonly [string, string]> = [
  ["commit.gpgsign", "false"],
  ["tag.gpgsign", "false"],
  ["init.defaultBranch", "main"],
  ["core.hooksPath", "/dev/null"],
  // Config (not GIT_AUTHOR_*/GIT_COMMITTER_* env) so code under test can
  // still set its own identity with `git -c user.name=...`.
  ["user.name", "Fleet Test"],
  ["user.email", "fleet-test@example.invalid"],
];

/** Env entries that isolate git from host system/global config. */
export function hermeticGitEnv(): EnvRecord {
  const env: EnvRecord = {
    GIT_CONFIG_GLOBAL: "/dev/null",
    GIT_CONFIG_NOSYSTEM: "1",
    GIT_TERMINAL_PROMPT: "0",
    GIT_CONFIG_COUNT: String(GIT_CONFIG_OVERRIDES.length),
  };
  GIT_CONFIG_OVERRIDES.forEach(([key, value], index) => {
    env[`GIT_CONFIG_KEY_${index}`] = key;
    env[`GIT_CONFIG_VALUE_${index}`] = value;
  });
  return env;
}

/**
 * Build a child-process env from `base` (default: `process.env`):
 * inherited `GIT_*` variables are dropped, inherited credential-like names
 * ({@link SECRET_ENV_NAME_PATTERN}) are blanked, then hermetic git settings,
 * {@link DUMMY_CREDENTIALS}, and caller `overrides` are applied.
 *
 * An `undefined` override blanks the key (`""`) rather than deleting it:
 * a child Bun auto-loads `.env` from its cwd and fills only *absent* keys,
 * so deletion would let a real `scripts/fleet/.env` credential leak in.
 * Fleet code treats blank values as missing.
 */
export function hermeticEnv(
  overrides: Readonly<Record<string, string | undefined>> = {},
  base: Readonly<Record<string, string | undefined>> = process.env
): EnvRecord {
  const env: EnvRecord = {};
  for (const [key, value] of Object.entries(base)) {
    if (value === undefined) continue;
    // Drop every inherited GIT_* (GIT_DIR/GIT_INDEX_FILE from git hooks,
    // GIT_CONFIG_COUNT/KEY_n host overrides such as commit.gpgsign=true).
    if (key.startsWith("GIT_")) continue;
    env[key] = SECRET_ENV_NAME_PATTERN.test(key) ? "" : value;
  }
  Object.assign(env, hermeticGitEnv(), DUMMY_CREDENTIALS);
  for (const [key, value] of Object.entries(overrides)) {
    env[key] = value ?? "";
  }
  return env;
}

/**
 * Rewrite `process.env` in place so in-process code and children that
 * inherit the env are hermetic. Overrides values Bun auto-loaded from
 * `.env` files.
 */
export function applyHermeticProcessEnv(): void {
  const target = hermeticEnv({}, process.env);
  for (const key of Object.keys(process.env)) {
    if (!(key in target)) delete process.env[key];
  }
  Object.assign(process.env, target);
}
