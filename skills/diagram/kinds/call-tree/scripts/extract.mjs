// @ts-check
import { writeFileSync } from "node:fs";
import path from "node:path";
import { checkGraph, GraphError } from "../../../scripts/graph.mjs";
import { runKind, typescriptFor } from "../../../scripts/typescript.mjs";

/** @import { CallExpression, Declaration, FunctionLikeDeclaration, JsxTagNameExpression, NamedDeclaration, Node, Program, SourceFile } from "typescript" */
/** @import { TS } from "../../../scripts/typescript.mjs" */
/** @import { Edge, Group, Node as GraphNode } from "../../../scripts/graph.mjs" */
/** @typedef {{ decl: Declaration, name: string, component?: boolean }} Reached */

const USAGE = "usage: extract.mjs <file.ts> --function <name or Class.method> [--typescript <path>] [--out <graph.json>]";

/** @param {string[]} argv */
function parseArgs(argv) {
  const args = [...argv];
  const flag = (/** @type {string} */ name) => {
    const i = args.indexOf(name);
    return i >= 0 ? args.splice(i, 2)[1] : undefined;
  };
  const options = { function: flag("--function"), typescript: flag("--typescript"), out: flag("--out") };
  if (args.length !== 1 || !options.function) throw new GraphError(USAGE);
  return { file: path.resolve(args[0]), ...options, function: options.function };
}

/**
 * @param {TS} ts
 * @param {string} file
 */
function createProgram(ts, file) {
  const config = ts.findConfigFile(path.dirname(file), ts.sys.fileExists);
  if (!config) {
    const options = { allowJs: true, noEmit: true, jsx: ts.JsxEmit.Preserve, target: ts.ScriptTarget.Latest, moduleResolution: ts.ModuleResolutionKind.Node10 };
    return { program: ts.createProgram([file], options), root: path.dirname(file) };
  }
  const { config: json } = ts.readConfigFile(config, ts.sys.readFile);
  const { options } = ts.parseJsonConfigFileContent(json, ts.sys, path.dirname(config));
  return { program: ts.createProgram([file], { jsx: ts.JsxEmit.Preserve, ...options, noEmit: true }), root: path.dirname(config) };
}

/** @param {string} fileName */
function packageOf(fileName) {
  const parts = fileName.split(/[\\/]/);
  const i = parts.lastIndexOf("node_modules");
  return parts[i + 1].startsWith("@") ? `${parts[i + 1]}/${parts[i + 2]}` : parts[i + 1];
}

/**
 * @param {TS} ts
 * @param {Program} program
 * @param {string} root
 * @param {string} entryFile
 * @param {string} entryName
 */
function extract(ts, program, root, entryFile, entryName) {
  const checker = program.getTypeChecker();
  /** @type {Map<string, Pick<Group, "id" | "label">>} */
  const groups = new Map();
  /** @type {Map<string, { node: Pick<GraphNode, "id" | "label" | "group">, decl: Declaration, leaf: boolean }>} */
  const nodes = new Map();
  /** @type {Map<string, Pick<Edge, "from" | "to">>} */
  const edges = new Map();
  const rendered = new Set();

  /** @type {(decl: Node) => FunctionLikeDeclaration | undefined} */
  const bodyOf = (decl) => {
    if (ts.isVariableDeclaration(decl) && decl.initializer && ts.isFunctionLike(decl.initializer)) return decl.initializer;
    if ((ts.isFunctionDeclaration(decl) || ts.isMethodDeclaration(decl) || ts.isFunctionExpression(decl) || ts.isArrowFunction(decl)) && decl.body) {
      return decl;
    }
    return undefined;
  };
  /** @type {(decl: Declaration) => string} */
  const nameOf = (decl) => {
    const own = /** @type {NamedDeclaration} */ (decl).name?.getText() ?? "default";
    const owner = /** @type {NamedDeclaration} */ (decl.parent);
    return ts.isMethodDeclaration(decl) && owner.name ? `${/** @type {{ text: string }} */ (owner.name).text}.${own}` : own;
  };
  const isPackage = (/** @type {SourceFile} */ sf) => program.isSourceFileFromExternalLibrary(sf) || /[\\/]node_modules[\\/]/.test(sf.fileName);
  const isFunction = (/** @type {Declaration} */ decl) =>
    ts.isFunctionDeclaration(decl) || ts.isMethodDeclaration(decl) || ts.isMethodSignature(decl) || Boolean(bodyOf(decl));

  const addNode = (/** @type {Reached} */ { decl, name, component }) => {
    const sf = decl.getSourceFile();
    const leaf = isPackage(sf);
    const group = leaf ? packageOf(sf.fileName) : path.relative(root, sf.fileName);
    const id = `${group}#${name}`;
    if (!groups.has(group)) groups.set(group, { id: group, label: leaf ? `${group} (package)` : group });
    if (!nodes.has(id)) nodes.set(id, { node: { id, label: name, group }, decl, leaf });
    if (component) rendered.add(id);
    return id;
  };

  const symbolAt = (/** @type {Node} */ node) => {
    const symbol = checker.getSymbolAtLocation(node);
    return symbol && symbol.flags & ts.SymbolFlags.Alias ? checker.getAliasedSymbol(symbol) : symbol;
  };

  const isOnlyNamespace = (/** @type {Node} */ node) => {
    const flags = symbolAt(node)?.flags ?? 0;
    return Boolean(flags & ts.SymbolFlags.Module) && !(flags & (ts.SymbolFlags.Function | ts.SymbolFlags.Variable | ts.SymbolFlags.Class));
  };

  /** @type {(tag: Node) => Reached | undefined} */
  const packageComponentOf = (tag) => {
    const symbol = symbolAt(tag);
    const decl = symbol?.declarations?.find((d) => isPackage(d.getSourceFile()));
    if (!symbol || !decl) return undefined;
    if (ts.isPropertyAccessExpression(tag) && !isOnlyNamespace(tag.expression)) {
      const owner = packageComponentOf(tag.expression);
      return owner && { decl: owner.decl, name: `${owner.name}.${tag.name.text}` };
    }
    return { decl, name: /^_?default$/.test(symbol.name) ? tag.getText() : symbol.name };
  };

  /** @type {(tag: JsxTagNameExpression) => Reached | undefined} */
  const componentOf = (tag) => {
    if (ts.isIdentifier(tag) && /^[a-z]/.test(tag.text)) return undefined;
    const fromPackage = packageComponentOf(tag);
    if (fromPackage) return fromPackage;
    for (const own of symbolAt(tag)?.declarations ?? []) {
      const decl = ts.isClassDeclaration(own) ? own.members.find((m) => m.name?.getText() === "render") : own;
      const isMember = ts.isMethodDeclaration(own) || ts.isMethodSignature(own);
      const canChange = ts.isVariableDeclaration(own) && !(ts.getCombinedNodeFlags(own) & ts.NodeFlags.Const);
      if (decl && !isMember && !canChange && bodyOf(decl)) return { decl, name: nameOf(decl) };
    }
    return undefined;
  };

  const calleeOf = (/** @type {CallExpression} */ call) => {
    const symbol = symbolAt(call.expression);
    const decl = symbol?.declarations?.find((d) => bodyOf(d)) ?? symbol?.declarations?.[0];
    if (!decl || !isFunction(decl)) return undefined;
    const sf = decl.getSourceFile();
    if (program.isSourceFileDefaultLibrary(sf)) return undefined;
    if (!isPackage(sf) && !bodyOf(decl)) return undefined;
    return decl;
  };

  const callsIn = (/** @type {Declaration} */ fn) => {
    /** @type {Reached[]} */
    const found = [];
    const walk = (/** @type {Node} */ node) => {
      if (ts.isCallExpression(node)) {
        const decl = calleeOf(node);
        if (decl) found.push({ decl, name: nameOf(decl) });
      }
      if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
        const component = componentOf(node.tagName);
        if (component) found.push({ ...component, component: true });
      }
      ts.forEachChild(node, walk);
    };
    ts.forEachChild(/** @type {FunctionLikeDeclaration} */ (bodyOf(fn)), walk);
    return found;
  };

  const entry = findEntry(ts, /** @type {SourceFile} */ (program.getSourceFile(entryFile)), entryName, bodyOf, nameOf);
  const queue = [addNode({ decl: entry, name: nameOf(entry) })];
  const queued = new Set(queue);
  for (let i = 0; i < queue.length; i++) {
    const from = /** @type {{ node: { id: string }, decl: Declaration, leaf: boolean }} */ (nodes.get(queue[i]));
    if (from.leaf) continue;
    for (const reached of callsIn(from.decl)) {
      const to = addNode(reached);
      if (!queued.has(to)) queue.push(to);
      queued.add(to);
      edges.set(`${from.node.id} -> ${to}`, { from: from.node.id, to });
    }
  }

  return {
    title: `Calls from ${entryName} in ${path.basename(entryFile)}`,
    groups: [...groups.values()],
    nodes: [...nodes.values()].map(({ node }) => (rendered.has(node.id) ? { ...node, component: true } : node)),
    edges: [...edges.values()],
  };
}

/**
 * @param {TS} ts
 * @param {SourceFile} sf
 * @param {string} name
 * @param {(decl: Node) => FunctionLikeDeclaration | undefined} bodyOf
 * @param {(decl: Declaration) => string} nameOf
 * @returns {Declaration}
 */
function findEntry(ts, sf, name, bodyOf, nameOf) {
  /** @type {Declaration | undefined} */
  let found;
  /** @param {Node} node */
  const visit = (node) => {
    if (found) return;
    if ((ts.isFunctionDeclaration(node) || ts.isMethodDeclaration(node) || ts.isVariableDeclaration(node)) && node.name && bodyOf(node)) {
      if (nameOf(node) === name) found = node;
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
  if (!found) throw new GraphError(`${sf.fileName}: no function named ${name}`);
  return found;
}

runKind(async () => {
  const options = parseArgs(process.argv.slice(2));
  const ts = typescriptFor(options.file, options.typescript);
  const { program, root } = createProgram(ts, options.file);
  const graph = extract(ts, program, root, options.file, options.function);
  checkGraph(graph, options.file);
  const text = `${JSON.stringify(graph, null, 2)}\n`;
  if (options.out) writeFileSync(options.out, text);
  else process.stdout.write(text);
});
