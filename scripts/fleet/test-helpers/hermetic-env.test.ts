import { afterEach, describe, expect, test } from "bun:test";
import { spawnSync } from "node:child_process";
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import {
  BUN_EXECUTABLE,
  DUMMY_CREDENTIALS,
  hermeticEnv,
  SECRET_ENV_NAME_PATTERN,
} from "./hermetic-env";

const SCRATCH_ROOT = path.join(import.meta.dir, ".test-scratch-hermetic");

afterEach(() => {
  rmSync(SCRATCH_ROOT, { recursive: true, force: true });
});

function signingForcedHostEnv(): Record<string, string> {
  mkdirSync(SCRATCH_ROOT, { recursive: true });
  const globalConfig = path.join(SCRATCH_ROOT, "host.gitconfig");
  writeFileSync(
    globalConfig,
    // Identity is present so the unprotected commit can fail only on signing.
    "[user]\n\tname = Host User\n\temail = host@example.invalid\n" +
      "[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = false\n"
  );
  return {
    PATH: process.env.PATH ?? "",
    HOME: SCRATCH_ROOT,
    GIT_CONFIG_GLOBAL: globalConfig,
    GIT_CONFIG_COUNT: "1",
    GIT_CONFIG_KEY_0: "commit.gpgsign",
    GIT_CONFIG_VALUE_0: "true",
    GIT_DIR: path.join(SCRATCH_ROOT, "not-a-repo"),
    JULES_API_KEY: "real-looking-jules-key", // pragma: allowlist secret
    GITHUB_TOKEN: "real-looking-github-token", // pragma: allowlist secret
    FLEET_APP_PRIVATE_KEY: "real-looking-private-key", // pragma: allowlist secret
  };
}

function commitInFreshRepo(env: Record<string, string>): number | null {
  const repo = path.join(SCRATCH_ROOT, `repo-${Math.random().toString(36).slice(2)}`);
  mkdirSync(repo, { recursive: true });
  const run = (...args: string[]) => spawnSync("git", args, { cwd: repo, env, encoding: "utf8" });
  run("init", "-q", "-b", "main");
  return run("commit", "-q", "--allow-empty", "-m", "fixture").status;
}

function runBunEval(cwd: string, env: Record<string, string>, code: string): string {
  const result = spawnSync(BUN_EXECUTABLE, ["--eval", code], { cwd, env, encoding: "utf8" });
  expect(result.status).toBe(0);
  return result.stdout.trim();
}

describe("hermetic test env (#819)", () => {
  test("preload replaces real credentials with dummy values", () => {
    const hint = "preload inactive: run `bun test` from scripts/fleet/ so bunfig.toml loads";
    for (const [key, value] of Object.entries(DUMMY_CREDENTIALS)) {
      if (process.env[key] !== value) throw new Error(`${hint} (${key} is not the dummy value)`);
    }
    const leaked = Object.entries(process.env)
      .filter(([key]) => SECRET_ENV_NAME_PATTERN.test(key) && !key.startsWith("GIT_CONFIG_"))
      .filter(([key, value]) => value !== "" && value !== DUMMY_CREDENTIALS[key])
      .map(([key]) => key);
    expect(leaked).toEqual([]);
    expect(process.env.GIT_CONFIG_GLOBAL).toBe("/dev/null");
    expect(process.env.GIT_CONFIG_NOSYSTEM).toBe("1");
  });

  test("git commit succeeds under a host config that forces signing", () => {
    const host = signingForcedHostEnv();
    const unprotected: Record<string, string> = { ...host };
    delete unprotected.GIT_DIR;
    expect(commitInFreshRepo(unprotected)).not.toBe(0);
    expect(commitInFreshRepo(hermeticEnv({}, host))).toBe(0);
  });

  test("strips host git location/config variables and applies overrides", () => {
    const env = hermeticEnv(
      { FLEET_BASE_BRANCH: "main", GITHUB_TOKEN: undefined },
      signingForcedHostEnv()
    );
    expect(env.GIT_DIR).toBeUndefined();
    expect(env.GIT_CONFIG_GLOBAL).toBe("/dev/null");
    expect(env.GITHUB_TOKEN).toBe("");
    expect(env.JULES_API_KEY).toBe(DUMMY_CREDENTIALS.JULES_API_KEY);
    expect(env.FLEET_APP_PRIVATE_KEY).toBe("");
    expect(env.FLEET_BASE_BRANCH).toBe("main");
    const signingKeys = Object.entries(env).filter(
      ([key, value]) => key.startsWith("GIT_CONFIG_VALUE_") && value === "true"
    );
    expect(signingKeys).toEqual([]);
  });

  test("child bun spawned via execPath sees dummy credentials", () => {
    const result = spawnSync(
      BUN_EXECUTABLE,
      ["--eval", "console.log(process.env.JULES_API_KEY + ' ' + process.env.GITHUB_TOKEN)"],
      { cwd: import.meta.dir, env: hermeticEnv({}, signingForcedHostEnv()), encoding: "utf8" }
    );
    expect(result.status).toBe(0);
    expect(result.stdout.trim()).toBe(
      `${DUMMY_CREDENTIALS.JULES_API_KEY} ${DUMMY_CREDENTIALS.GITHUB_TOKEN}`
    );
  });

  test("a removed credential stays unset when the child cwd has a .env", () => {
    mkdirSync(SCRATCH_ROOT, { recursive: true });
    writeFileSync(
      path.join(SCRATCH_ROOT, ".env"),
      "JULES_API_KEY=from-dotenv\nFLEET_APP_PRIVATE_KEY=from-dotenv\n" // pragma: allowlist secret
    );
    const out = runBunEval(
      SCRATCH_ROOT,
      hermeticEnv({ JULES_API_KEY: undefined }, signingForcedHostEnv()),
      "console.log((process.env.JULES_API_KEY || 'UNSET') + ' ' + (process.env.FLEET_APP_PRIVATE_KEY || 'UNSET'))"
    );
    expect(out).toBe("UNSET UNSET");
  });
});
