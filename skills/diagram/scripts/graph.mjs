// @ts-check
import { readFileSync } from "node:fs";

export const COLOURS = {
  added: { stroke: "#2e7d32", fill: "#e8f5e9" },
  removed: { stroke: "#c62828", fill: "#ffebee" },
  unchanged: { stroke: "#757575", fill: "#f5f5f5" },
  mismatch: { stroke: "#ef8f00", fill: "#fff3e0" },
};

/** @typedef {keyof typeof COLOURS} Mark */
/** @typedef {{ id: string, label: string, mark: Mark }} Group */
/** @typedef {{ id: string, label: string, group?: string, component?: boolean, mark: Mark }} Node */
/** @typedef {{ from: string, to: string, label: string, mark: Mark }} Edge */
/** @typedef {Group | Node | Edge} Item */
/** @typedef {{ title: string, groups: Group[], nodes: Node[], edges: Edge[] }} Graph */
/**
 * @typedef {{ id: string, label?: string, group?: string, component?: boolean, mark?: string }} RawShape
 * @typedef {{ from: string, to: string, label?: string, mark?: string }} RawEdge
 * @typedef {{ title?: string, groups?: RawShape[], nodes?: RawShape[], edges?: RawEdge[] }} RawGraph
 */
/** @typedef {"group" | "node" | "edge"} Kind */
/** @typedef {"groups" | "nodes" | "edges"} Key */
/** @typedef {[Kind, Key, (item: any) => string, string[]]} Section */

export class GraphError extends Error {}

/** @param {string} path */
export function loadGraph(path) {
  let graph;
  try {
    graph = JSON.parse(readFileSync(path, "utf8"));
  } catch (e) {
    throw new GraphError(`${path}: ${/** @type {Error} */ (e).message}`);
  }
  return checkGraph(graph, path);
}

/**
 * @param {RawGraph} graph
 * @returns {Graph}
 */
export function checkGraph(graph, name = "graph") {
  /** @type {(msg: string) => never} */
  const fail = (msg) => { throw new GraphError(`${name}: ${msg}`); };
  const groups = graph.groups ?? [];
  const nodes = graph.nodes ?? [];
  const edges = graph.edges ?? [];
  const groupIds = new Set();
  for (const g of groups) {
    if (!g.id) fail("a group has no id");
    if (groupIds.has(g.id)) fail(`group ${g.id} appears twice`);
    groupIds.add(g.id);
  }
  const nodeIds = new Set();
  for (const n of nodes) {
    if (!n.id) fail("a node has no id");
    if (nodeIds.has(n.id)) fail(`node ${n.id} appears twice`);
    if (n.group && !groupIds.has(n.group)) fail(`node ${n.id} is in unknown group ${n.group}`);
    nodeIds.add(n.id);
  }
  const edgeKeys = new Set();
  for (const e of edges) {
    if (!nodeIds.has(e.from) || !nodeIds.has(e.to)) fail(`edge ${e.from} -> ${e.to} names an unknown node`);
    if (edgeKeys.has(edgeKey(e))) fail(`edge ${e.from} -> ${e.to} appears twice`);
    edgeKeys.add(edgeKey(e));
  }
  for (const item of [...groups, ...nodes, ...edges]) {
    if (item.mark !== undefined && !Object.hasOwn(COLOURS, item.mark)) fail(`unknown mark ${item.mark}`);
  }
  const markOf = (/** @type {string | undefined} */ mark) => /** @type {Mark} */ (mark ?? "unchanged");
  return {
    title: graph.title ?? "",
    groups: groups.map((g) => ({ label: g.id, ...g, mark: markOf(g.mark) })),
    nodes: nodes.map((n) => ({ label: n.id, ...n, mark: markOf(n.mark) })),
    edges: edges.map((e) => ({ label: "", ...e, mark: markOf(e.mark) })),
  };
}

/** @param {{ from: string, to: string }} edge */
export function edgeKey(edge) {
  return `${edge.from} -> ${edge.to}`;
}

/** @type {Section[]} */
export const SECTIONS = [
  ["group", "groups", (/** @type {Group} */ g) => g.id, ["label", "mark"]],
  ["node", "nodes", (/** @type {Node} */ n) => n.id, ["label", "group", "mark"]],
  ["edge", "edges", edgeKey, ["label", "mark"]],
];

/**
 * @param {Graph} left
 * @param {Graph} right
 * @param {Key} key
 * @param {(item: Item) => string} idOf
 * @returns {Array<[string, Item | undefined, Item | undefined]>}
 */
export function pair(left, right, key, idOf) {
  /** @type {Item[]} */
  const leftItems = left[key];
  /** @type {Item[]} */
  const rightItems = right[key];
  const lefts = new Map(leftItems.map((item) => [idOf(item), item]));
  const rights = new Map(rightItems.map((item) => [idOf(item), item]));
  /** @type {Array<[string, Item | undefined, Item | undefined]>} */
  const pairs = [...rights].map(([id, item]) => [id, lefts.get(id), item]);
  for (const [id, item] of lefts) if (!rights.has(id)) pairs.push([id, item, undefined]);
  return pairs;
}

/**
 * @param {Graph} graph
 * @param {Kind} kind
 * @param {Item} item
 */
export function describe(graph, kind, item) {
  if (kind === "edge" && "from" in item) {
    const name = (/** @type {string} */ id) => /** @type {Node} */ (graph.nodes.find((n) => n.id === id)).label;
    const label = item.label ? ` (${item.label})` : "";
    return `edge ${name(item.from)} -> ${name(item.to)}${label}`;
  }
  return `${kind} ${item.label}`;
}

/** @param {Graph} graph */
export function differences(graph) {
  /** @type {Array<[Kind, Item]>} */
  const items = [
    ...graph.groups.map((g) => /** @type {[Kind, Item]} */ (["group", g])),
    ...graph.nodes.map((n) => /** @type {[Kind, Item]} */ (["node", n])),
    ...graph.edges.map((e) => /** @type {[Kind, Item]} */ (["edge", e])),
  ];
  return items
    .filter(([, item]) => item.mark !== "unchanged")
    .map(([kind, item]) => ({ mark: item.mark, text: `${item.mark} ${describe(graph, kind, item)}` }));
}

export const escape = (/** @type {unknown} */ s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

/**
 * @param {Kind} kind
 * @param {Item} item
 */
export function changeName(kind, item) {
  return "from" in item ? `dependency ${edgeKey(item)}` : `${kind === "node" ? "module" : kind} ${item.id}`;
}

/** @typedef {{ word: "missing" | "extra", mark: Mark, kind: Kind, id: string, item: Item }} Finding */

/**
 * @param {Graph} plan
 * @param {Graph} proof
 */
export function unmet(plan, proof) {
  /** @type {Finding[]} */
  const found = [];
  for (const [kind, key, idOf] of SECTIONS.slice(1)) {
    for (const [id, before, item] of pair(plan, proof, key, idOf)) {
      const wanted = before?.mark ?? "unchanged";
      const got = item?.mark ?? "unchanged";
      if (wanted === got) continue;
      if (before && wanted !== "unchanged") found.push({ word: "missing", mark: wanted, kind, id, item: item ?? before });
      if (item && got !== "unchanged") found.push({ word: "extra", mark: got, kind, id, item });
    }
  }
  return found;
}

/** @param {string} path */
export function factsOf(path) {
  try {
    return JSON.parse(readFileSync(path, "utf8"));
  } catch {
    return {};
  }
}

/** @param {() => Promise<void>} main */
export function runCli(main) {
  main().catch((e) => {
    console.error(e instanceof GraphError ? e.message : e.stack);
    process.exit(2);
  });
}
