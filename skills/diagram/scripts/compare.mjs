// @ts-check
import { readFileSync } from "node:fs";
import { GraphError, SECTIONS, describe, loadGraph, pair, runCli } from "./graph.mjs";

/** @import { Graph } from "./graph.mjs" */

const CODE_KINDS = ["python-cli", "call-tree"];

/** @param {string} path */
function kindOf(path) {
  try {
    return JSON.parse(readFileSync(path, "utf8")).kind;
  } catch {
    return undefined;
  }
}

/**
 * @param {Graph} plan
 * @param {Graph} proof
 * @param {boolean} helpersFree
 */
function compare(plan, proof, helpersFree) {
  /** @type {string[]} */
  const lines = [];
  const planned = new Set(plan.nodes.map((n) => n.id));
  for (const [kind, key, idOf, fields] of SECTIONS) {
    const pairs = pair(plan, proof, key, idOf);
    for (const [, before, item] of pairs) {
      if (!item && before) lines.push(`missing ${describe(plan, kind, before)}`);
    }
    for (const [, before, item] of pairs) {
      if (!item) continue;
      if (!before) {
        const helper = kind === "node" || (kind === "edge" && "from" in item && !(planned.has(item.from) && planned.has(item.to)));
        if (helpersFree && helper) continue;
        lines.push(`extra ${describe(proof, kind, item)}`);
        continue;
      }
      const was = /** @type {Record<string, unknown>} */ (before);
      const now = /** @type {Record<string, unknown>} */ (item);
      const changes = fields
        .filter((f) => (was[f] ?? "") !== (now[f] ?? ""))
        .map((f) => `${f} ${was[f] ?? "(none)"}, now ${now[f] ?? "(none)"}`);
      const name = describe(plan, kind, kind === "edge" ? { ...before, label: "" } : before);
      if (changes.length) lines.push(`changed ${name}: ${changes.join("; ")}`);
    }
  }
  return lines;
}

runCli(async () => {
  const [planPath, proofPath] = process.argv.slice(2);
  if (!planPath || !proofPath) throw new GraphError("usage: compare.mjs <plan.json> <proof.json>");
  const lines = compare(loadGraph(planPath), loadGraph(proofPath), CODE_KINDS.includes(kindOf(proofPath)));
  for (const line of lines) console.log(line);
  process.exitCode = lines.length ? 1 : 0;
});
