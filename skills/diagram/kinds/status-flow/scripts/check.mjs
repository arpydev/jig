// @ts-check
import { readFileSync } from "node:fs";
import { GraphError, loadGraph, runCli } from "../../../scripts/graph.mjs";

/** @import { Graph } from "../../../scripts/graph.mjs" */
/** @typedef {{ name: string, says?: string, never?: string, reach?: string, unless?: string[] }} Rule */
/** @typedef {{ start: string[], flags: Record<string, string[]>, rules: Rule[] }} Rules */
/** @typedef {{ node: string, flags: string[], parent: State | null }} State */

/**
 * @param {string} path
 * @param {Graph} graph
 * @returns {Rules}
 */
function loadRules(path, graph) {
  /** @type {any} */
  let rules;
  try {
    rules = JSON.parse(readFileSync(path, "utf8"));
  } catch (e) {
    throw new GraphError(`${path}: ${/** @type {Error} */ (e).message}`);
  }
  /** @type {(msg: string) => never} */
  const fail = (msg) => { throw new GraphError(`${path}: ${msg}`); };
  const states = new Set(graph.nodes.map((n) => n.id));
  const state = (/** @type {string} */ id, /** @type {string} */ where) => {
    if (!states.has(id)) fail(`${where} names unknown state ${id}`);
  };
  if (!Array.isArray(rules.start) || !rules.start.length) fail("start must list at least one state");
  rules.start.forEach((/** @type {string} */ s) => state(s, "start"));
  /** @type {Record<string, unknown>} */
  const flags = rules.flags ?? {};
  for (const [flag, setBy] of Object.entries(flags)) {
    if (!Array.isArray(setBy)) fail(`flag ${flag} must list the states that set it`);
    setBy.forEach((/** @type {string} */ s) => state(s, `flag ${flag}`));
  }
  if (!Array.isArray(rules.rules) || !rules.rules.length) fail("rules must list at least one rule");
  const names = new Set();
  for (const rule of rules.rules) {
    if (!rule.name) fail("a rule has no name");
    if (names.has(rule.name)) fail(`rule ${rule.name} appears twice`);
    names.add(rule.name);
    const where = `rule ${rule.name}`;
    if (("never" in rule) === ("reach" in rule)) fail(`${where} needs exactly one of never or reach`);
    state(rule.never ?? rule.reach, where);
    if (rule.unless !== undefined) {
      if (!("never" in rule)) fail(`${where}: unless only goes with never`);
      for (const flag of rule.unless) if (!Object.hasOwn(flags, flag)) fail(`${where} names unknown flag ${flag}`);
    }
  }
  // why: the checks above fail on any flag that doesn't list states.
  return { start: rules.start, flags: /** @type {Record<string, string[]>} */ (flags), rules: rules.rules };
}

/**
 * @param {Graph} graph
 * @param {Rules} rules
 */
function explore(graph, rules) {
  /** @type {Map<string, string[]>} */
  const next = new Map(graph.nodes.map((n) => [n.id, []]));
  // why: checkGraph rejects an edge to an unknown node, so every from has a list.
  const nextOf = (/** @type {string} */ id) => /** @type {string[]} */ (next.get(id));
  for (const e of graph.edges) if (e.mark !== "removed") nextOf(e.from).push(e.to);
  const flagsAt = (/** @type {string} */ node, /** @type {string[]} */ held) => {
    const flags = new Set(held);
    for (const [flag, setBy] of Object.entries(rules.flags)) if (setBy.includes(node)) flags.add(flag);
    return [...flags].sort();
  };
  const key = (/** @type {State} */ s) => `${s.node}|${s.flags.join(",")}`;
  /** @type {Map<string, State>} */
  const seen = new Map();
  /** @type {State[]} */
  const queue = [];
  for (const node of rules.start) {
    /** @type {State} */
    const s = { node, flags: flagsAt(node, []), parent: null };
    if (!seen.has(key(s))) { seen.set(key(s), s); queue.push(s); }
  }
  for (let i = 0; i < queue.length; i++) {
    const at = queue[i];
    for (const node of nextOf(at.node)) {
      /** @type {State} */
      const s = { node, flags: flagsAt(node, at.flags), parent: at };
      if (!seen.has(key(s))) { seen.set(key(s), s); queue.push(s); }
    }
  }
  return queue;
}

/**
 * @param {Graph} graph
 * @param {State} s
 */
function pathTo(graph, s) {
  const label = (/** @type {string} */ id) => /** @type {Graph["nodes"][number]} */ (graph.nodes.find((n) => n.id === id)).label;
  /** @type {string[]} */
  const steps = [];
  for (let /** @type {State | null} */ at = s; at; at = at.parent) steps.unshift(label(at.node));
  return steps.join(" -> ");
}

runCli(async () => {
  const [graphPath, rulesPath, ...rest] = process.argv.slice(2);
  if (!graphPath || !rulesPath || rest.length) throw new GraphError("usage: check.mjs <graph.json> <rules.json>");
  const graph = loadGraph(graphPath);
  const rules = loadRules(rulesPath, graph);
  const visited = explore(graph, rules);
  /** @type {string[]} */
  const broken = [];
  for (const rule of rules.rules) {
    const head = `broken ${rule.name}${rule.says ? ` (${rule.says})` : ""}`;
    if ("reach" in rule) {
      if (!visited.some((s) => s.node === rule.reach)) {
        broken.push(`${head}: ${/** @type {Graph["nodes"][number]} */ (graph.nodes.find((n) => n.id === rule.reach)).label} is never reached`);
      }
      continue;
    }
    const excused = (/** @type {State} */ s) => (rule.unless?.length ?? 0) > 0 && /** @type {string[]} */ (rule.unless).every((flag) => s.flags.includes(flag));
    const breach = visited.find((s) => s.node === rule.never && !excused(s));
    if (breach) broken.push(`${head}: ${pathTo(graph, breach)}`);
  }
  if (broken.length) {
    console.log(broken.join("\n"));
    process.exit(1);
  }
  console.log(`${rules.rules.length} rules hold`);
});
