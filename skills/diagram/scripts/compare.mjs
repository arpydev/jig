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
 * @param {Graph} proof
 * @param {Set<string>} planned
 * @param {string} from
 * @param {string} to
 */
function reaches(proof, planned, from, to) {
  const seen = new Set([from]);
  const queue = [from];
  while (queue.length) {
    const here = /** @type {string} */ (queue.shift());
    for (const e of proof.edges) {
      if (e.from !== here || e.mark === "removed") continue;
      if (e.to === to) return true;
      if (planned.has(e.to) || seen.has(e.to)) continue;
      seen.add(e.to);
      queue.push(e.to);
    }
  }
  return false;
}

/**
 * @param {Graph} plan
 * @param {Graph} proof
 * @param {boolean} code
 */
function compare(plan, proof, code) {
  /** @type {string[]} */
  const lines = [];
  const planned = new Set(plan.nodes.map((n) => n.id));
  for (const [kind, key, idOf, fields] of SECTIONS) {
    const pairs = pair(plan, proof, key, idOf);
    for (const [, before, item] of pairs) {
      if (!item && before) {
        const viaHelpers = code && kind === "edge" && "from" in before && before.mark !== "removed" && reaches(proof, planned, before.from, before.to);
        if (!viaHelpers) lines.push(`missing ${describe(plan, kind, before)}`);
      }
    }
    for (const [, before, item] of pairs) {
      if (!item) continue;
      if (!before) {
        const helper = kind === "node" || (kind === "edge" && "from" in item && !(planned.has(item.from) && planned.has(item.to)));
        if (code && helper) continue;
        lines.push(`extra ${describe(proof, kind, item)}`);
        continue;
      }
      const was = /** @type {Record<string, unknown>} */ (before);
      const now = /** @type {Record<string, unknown>} */ (item);
      const changes = fields
        .filter((f) => !(code && kind === "node" && f === "label"))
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
