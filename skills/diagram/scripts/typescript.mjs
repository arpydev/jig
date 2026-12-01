// @ts-check
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync, realpathSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { runCli } from "./graph.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const AST_TOOL = path.join(HERE, "..", "..", "ast", "scripts", "ast_tool.py");

/** @typedef {typeof import("typescript")} TS */

export class LookupError extends Error {}

// why: tested by capability, not version, so a TypeScript 7 that ships a JS API is taken up with no code change.
const JS_API = ["createProgram", "createSourceFile", "forEachChild", "SyntaxKind"];

/**
 * @param {"find" | "installed"} command
 * @param {string} file
 */
function lookUp(command, file) {
  try {
    return execFileSync("python3", [AST_TOOL, command, "typescript", "--repo", path.dirname(file)], {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "pipe"],
    }).trim();
  } catch (e) {
    throw new LookupError(`the ast lookup found no single TypeScript compiler: ${String(/** @type {{ stderr?: unknown }} */ (e).stderr).trim()}`);
  }
}

/**
 * @param {string} tsPath
 * @returns {{ name: string, version: string } | null}
 */
function manifestOf(tsPath) {
  const manifest = path.join(tsPath, "package.json");
  return existsSync(manifest) ? JSON.parse(readFileSync(manifest, "utf8")) : null;
}

/**
 * @param {string} tsPath
 * @returns {TS | null}
 */
function withJsApi(tsPath) {
  try {
    const ts = createRequire(import.meta.url)(tsPath);
    return JS_API.every((name) => ts[name] !== undefined) ? ts : null;
  } catch {
    return null;
  }
}

/** @param {string} tsPath */
function loadTypescript(tsPath) {
  const manifest = manifestOf(tsPath);
  if (!manifest) {
    throw new LookupError(`${tsPath} is not a TypeScript package; pass a TypeScript folder with the JS API with --typescript <path>`);
  }
  if (manifest.name !== "typescript") {
    throw new LookupError(`${tsPath} is ${manifest.name}, not typescript; pass a TypeScript folder with the JS API with --typescript <path>`);
  }
  const ts = withJsApi(tsPath);
  if (!ts) {
    throw new LookupError(
      `TypeScript ${manifest.version} has no JS API (${JS_API.join(", ")}); ask the developer for a folder whose ` +
        "TypeScript has one, such as TypeScript 5.x (`pnpm add typescript@5 --dir <folder>`), and pass it with --typescript <path>",
    );
  }
  return ts;
}

// why: an older saved compiler is a stopgap; warning on every run keeps us from staying on it by accident.
/**
 * @param {string} file
 * @param {string} usedPath
 */
function warnWhenOwnWorks(file, usedPath) {
  let own;
  try {
    own = lookUp("installed", file).split("\n").filter(Boolean);
  } catch {
    return;
  }
  for (const candidate of own) {
    if (realpathSync(candidate) === realpathSync(usedPath) || manifestOf(candidate)?.name !== "typescript") continue;
    if (!withJsApi(candidate)) continue;
    // why: both were checked as TypeScript packages above, so each has a manifest.
    const versionOf = (/** @type {string} */ p) => /** @type {{ version: string }} */ (manifestOf(p)).version;
    console.error(
      `the repository's own TypeScript ${versionOf(candidate)} at ${candidate} now has the JS API, ` +
        `but this run used TypeScript ${versionOf(usedPath)} at ${usedPath}; suggest the developer switch with ` +
        `\`python3 ~/.claude/skills/ast/scripts/ast_tool.py save typescript ${candidate}\``,
    );
  }
}

/**
 * @param {string} file
 * @param {string} [typescriptPath]
 */
export function typescriptFor(file, typescriptPath) {
  const usedPath = typescriptPath ? path.resolve(typescriptPath) : lookUp("find", file);
  const ts = loadTypescript(usedPath);
  warnWhenOwnWorks(file, usedPath);
  return ts;
}

/** @param {() => Promise<void>} main */
export function runKind(main) {
  runCli(async () => {
    try {
      await main();
    } catch (e) {
      if (!(e instanceof LookupError)) throw e;
      console.error(e.message);
      process.exit(3);
    }
  });
}
