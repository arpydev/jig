import { readFileSync } from "node:fs";
import path from "node:path";
import { GraphError } from "../../diagram/scripts/graph.mjs";
import { runKind, typescriptFor } from "../../diagram/scripts/typescript.mjs";

const USAGE = "usage: extract_typescript.mjs < {\"root\": <checkout>, \"files\": [<absolute path>, ...]}";

function programs(ts, root, files) {
  const groups = new Map();
  for (const file of files) {
    const found = ts.findConfigFile(path.dirname(file), ts.sys.fileExists);
    const config = found && !path.relative(root, found).startsWith("..") ? found : "";
    if (!groups.has(config)) groups.set(config, []);
    groups.get(config).push(file);
  }
  return [...groups].map(([config, group]) => {
    let options = { target: ts.ScriptTarget.Latest, moduleResolution: ts.ModuleResolutionKind.Node10 };
    if (config) {
      const { config: json } = ts.readConfigFile(config, ts.sys.readFile);
      options = ts.parseJsonConfigFileContent(json, ts.sys, path.dirname(config)).options;
    }
    return { config, files: group, program: ts.createProgram(group, { ...options, allowJs: true, noEmit: true }) };
  });
}

function packageOf(fileName) {
  const parts = fileName.split(/[\\/]/);
  const i = parts.lastIndexOf("node_modules");
  return parts[i + 1].startsWith("@") ? `${parts[i + 1]}/${parts[i + 2]}` : parts[i + 1];
}

function extractFile(ts, program, root, sf) {
  const checker = program.getTypeChecker();
  const entries = [];
  const lineOf = (node) => sf.getLineAndCharacterOfPosition(node.getStart(sf)).line + 1;
  const relative = path.relative(root, sf.fileName);
  const nameOf = (decl) => {
    const own = decl.name.getText(decl.getSourceFile());
    const owner = decl.parent;
    return (ts.isMethodDeclaration(decl) || ts.isPropertyDeclaration(decl)) && owner.name ? `${owner.name.text}.${own}` : own;
  };
  const add = (kind, name, node, symbol, place) =>
    entries.push({ kind, name, symbol, file: relative, line: lineOf(node), from: place.from, package: place.package });
  const isDefinition = (node) =>
    ts.isFunctionDeclaration(node) || ts.isClassDeclaration(node) || ts.isInterfaceDeclaration(node) ||
    ts.isTypeAliasDeclaration(node) || ts.isEnumDeclaration(node) || ts.isMethodDeclaration(node) ||
    (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && ts.isSourceFile(node.parent.parent.parent));

  const placeOf = (declSf) => {
    if (program.isSourceFileDefaultLibrary(declSf)) return null;
    if (program.isSourceFileFromExternalLibrary(declSf) || /[\\/]node_modules[\\/]/.test(declSf.fileName)) {
      return { from: null, package: packageOf(declSf.fileName) };
    }
    return { from: path.relative(root, declSf.fileName), package: null };
  };
  const resolve = (node) => resolveSymbol(checker.getSymbolAtLocation(node));
  const resolveSymbol = (found) => {
    let symbol = found;
    if (symbol && symbol.flags & ts.SymbolFlags.Alias) symbol = checker.getAliasedSymbol(symbol);
    const decls = symbol?.declarations ?? [];
    const decl = decls.find((d) => d.body) ?? decls[0];
    if (!decl) return { symbol: null, place: { from: null, package: null } };
    const place = placeOf(decl.getSourceFile());
    return place && { symbol: decl.name ? nameOf(decl) : symbol.name, place };
  };
  const calleeName = (expr) => (ts.isPropertyAccessExpression(expr) ? expr.name : expr);
  const moduleOf = (specifier) => {
    const target = checker.getSymbolAtLocation(specifier)?.valueDeclaration;
    if (target && ts.isSourceFile(target)) return placeOf(target) ?? { from: null, package: null };
    const bare = !/^[./]/.test(specifier.text);
    const parts = specifier.text.split("/");
    return { from: null, package: bare ? parts.slice(0, parts[0].startsWith("@") ? 2 : 1).join("/") : null };
  };
  const importsOf = (node) => {
    const place = moduleOf(node.moduleSpecifier);
    const bindings = ts.isImportDeclaration(node) ? node.importClause : node.exportClause;
    const names = [];
    if (ts.isImportDeclaration(node) && bindings?.name) names.push(["default", bindings.name]);
    const named = ts.isImportDeclaration(node) ? bindings?.namedBindings : bindings;
    if (named && (ts.isNamedImports(named) || ts.isNamedExports(named))) {
      for (const element of named.elements) names.push([(element.propertyName ?? element.name).text, element.name]);
    } else if (!names.length || named) {
      names.push(["*", node.moduleSpecifier]);
    }
    for (const [name, at] of names) {
      const target = name === "*" ? null : resolve(at);
      add("import", name, at, target?.symbol ?? null, place);
    }
  };

  const visit = (node) => {
    if (isDefinition(node) && node.name) {
      const name = nameOf(node);
      add("definition", name, node.name, name, { from: relative, package: null });
    }
    if ((ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) && node.moduleSpecifier && ts.isStringLiteral(node.moduleSpecifier)) {
      importsOf(node);
    }
    if (ts.isCallExpression(node) && node.arguments.length === 1 && ts.isStringLiteralLike(node.arguments[0]) &&
        (node.expression.kind === ts.SyntaxKind.ImportKeyword || (ts.isIdentifier(node.expression) && node.expression.text === "require"))) {
      add("import", "*", node.arguments[0], null, moduleOf(node.arguments[0]));
    }
    if (ts.isTypeReferenceNode(node) || (ts.isExpressionWithTypeArguments(node) && ts.isHeritageClause(node.parent))) {
      const named = ts.isTypeReferenceNode(node) ? node.typeName : node.expression;
      const at = ts.isQualifiedName(named) ? named.right : ts.isPropertyAccessExpression(named) ? named.name : named;
      const target = resolve(at);
      if (target) add("type", at.getText(sf), at, target.symbol, target.place);
    }
    if (ts.isCallExpression(node) || ts.isNewExpression(node)) {
      const callee = calleeName(node.expression);
      const target = resolve(callee);
      if (target) add("call", callee.getText(sf), callee, target.symbol, target.place);
    }
    ts.forEachChild(node, visit);
  };
  visit(sf);
  const moduleSymbol = checker.getSymbolAtLocation(sf);
  const exportStar = sf.statements.find((st) => ts.isExportDeclaration(st) && !st.exportClause) ?? sf;
  for (const exported of moduleSymbol ? checker.getExportsOfModule(moduleSymbol) : []) {
    const site = exported.declarations?.find((d) => d.getSourceFile() === sf);
    const target = resolveSymbol(exported);
    if (target) add("export", exported.name, site ? (site.name ?? site) : exportStar, target.symbol, target.place);
  }
  return entries;
}

runKind(async () => {
  let request;
  try {
    request = JSON.parse(readFileSync(0, "utf8"));
  } catch {
    throw new GraphError(USAGE);
  }
  const { root, files } = request;
  if (!files.length) {
    process.stdout.write("{}\n");
    return;
  }
  const ts = typescriptFor(files[0]);
  const out = {};
  let done = 0;
  for (const { config, files: group, program } of programs(ts, root, files)) {
    console.error(`code index: parsing ${group.length} files under ${config ? path.relative(root, config) : "no tsconfig.json"}`);
    for (const file of group) {
      const sf = program.getSourceFile(file);
      out[path.relative(root, file)] = sf ? extractFile(ts, program, root, sf) : [];
      done += 1;
      if (done % 500 === 0) console.error(`code index: parsed ${done}/${files.length} files`);
    }
  }
  process.stdout.write(`${JSON.stringify(out)}\n`);
});
