// @ts-check
import { GraphError, SECTIONS, changeName, describe, factsOf, loadGraph, pair, runCli, unmet } from "./graph.mjs";

/** @import { Graph } from "./graph.mjs" */

const CODE_KINDS = ["python-cli", "call-tree"];

/** @typedef {{ from: string, to: string, mark?: string }} PlannedEdge */

/**
 * @param {Graph} proof
 * @param {Set<string>} planned
 * @param {PlannedEdge} edge
 */
function reaches(proof, planned, edge) {
  const needAdded = edge.mark === "added";
  const seen = new Set([`${edge.from} false`]);
  /** @type {[string, boolean][]} */
  const queue = [[edge.from, false]];
  while (queue.length) {
    const [here, sawAdded] = /** @type {[string, boolean]} */ (queue.shift());
    for (const e of proof.edges) {
      if (e.from !== here || e.mark === "removed") continue;
      const saw = sawAdded || e.mark === "added";
      if (e.to === edge.to) {
        if (saw || !needAdded) return true;
        continue;
      }
      const key = `${e.to} ${saw}`;
      if (planned.has(e.to) || seen.has(key)) continue;
      seen.add(key);
      queue.push([e.to, saw]);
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
  /** @param {object} before */
  const excused = (before) => code && "from" in before && /** @type {PlannedEdge} */ (before).mark !== "removed" &&
    reaches(proof, planned, /** @type {PlannedEdge} */ (before));
  for (const [kind, key, idOf, fields] of SECTIONS) {
    const pairs = pair(plan, proof, key, idOf);
    for (const [, before, item] of pairs) {
      if (!item && before && !(kind === "edge" && excused(before))) lines.push(`missing ${describe(plan, kind, before)}`);
    }
    for (const [, before, item] of pairs) {
      if (!item) continue;
      if (!before) {
        const helper = (kind === "node" && !("component" in item && item.component)) || (kind === "edge" && "from" in item && !(planned.has(item.from) && planned.has(item.to)));
        if (code && helper) continue;
        lines.push(`extra ${describe(proof, kind, item)}`);
        continue;
      }
      const was = /** @type {Record<string, unknown>} */ (before);
      const now = /** @type {Record<string, unknown>} */ (item);
      const rerouted = kind === "edge" && now.mark === "removed" && excused(before);
      const changes = fields
        .filter((f) => !(code && f === "label"))
        .filter((f) => !(rerouted && f === "mark"))
        .filter((f) => (was[f] ?? "") !== (now[f] ?? ""))
        .map((f) => `${f} ${was[f] ?? "(none)"}, now ${now[f] ?? "(none)"}`);
      const name = describe(plan, kind, kind === "edge" ? { ...before, label: "" } : before);
      if (changes.length) lines.push(`changed ${name}: ${changes.join("; ")}`);
    }
  }
  return lines;
}

/**
 * @param {string} planPath
 * @param {string} proofPath
 */
function compareModules(planPath, proofPath) {
  const plan = loadGraph(planPath);
  const proof = loadGraph(proofPath);
  const { crates = [], unverified } = factsOf(proofPath);
  if (unverified) return [`unverified: ${unverified}`];
  const unchecked = /** @type {string[]} */ (factsOf(planPath).crates ?? []).filter((c) => !crates.includes(c));
  return [
    ...unchecked.map((c) => `missing crate ${c}: the proof didn't check it`),
    ...unmet(plan, proof).map((f) => `${f.word} ${f.mark} ${changeName(f.kind, f.item)}`),
  ];
}

runCli(async () => {
  const [planPath, proofPath] = process.argv.slice(2);
  if (!planPath || !proofPath) throw new GraphError("usage: compare.mjs <plan.json> <proof.json>");
  const { kind } = factsOf(proofPath);
  const planned = factsOf(planPath).kind;
  const lines = (planned === "rust-modules") !== (kind === "rust-modules")
    ? [`different kinds: the plan is ${planned ?? "unmarked"} and the proof is ${kind ?? "unmarked"}`]
    : kind === "rust-modules"
    ? compareModules(planPath, proofPath)
    : compare(loadGraph(planPath), loadGraph(proofPath), CODE_KINDS.includes(kind));
  for (const line of lines) console.log(line);
  process.exitCode = lines.length ? 1 : 0;
});
