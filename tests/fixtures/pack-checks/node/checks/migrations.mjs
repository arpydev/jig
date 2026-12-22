import { existsSync, readFileSync, readdirSync } from "node:fs";

const VERSION = 1;

function count(files, one, many) {
  return files.length === 1 ? `1 migration ${one}` : `${files.length} migrations ${many}`;
}

function check() {
  const files = existsSync("migrations") ? readdirSync("migrations").filter((f) => f.endsWith(".sql")).sort() : [];
  const unnumbered = files.filter((f) => !/^\d+_/.test(f));
  if (unnumbered.length > 0) {
    return { result: "fail", summary: count(unnumbered, "has no number", "have no number"), details: unnumbered };
  }
  const drops = files.filter((f) => /\bdrop\b/i.test(readFileSync(`migrations/${f}`, "utf8")));
  if (drops.length > 0) {
    return { result: "needs developer", summary: count(drops, "drops something", "drop something"), details: drops };
  }
  return { result: "pass", summary: `${files.length} migration${files.length === 1 ? "" : "s"}, none drops anything` };
}

const request = JSON.parse(readFileSync(0, "utf8"));
if (request.version !== VERSION) {
  throw new Error(`this check reads request version ${VERSION}, not ${request.version}`);
}
process.stdout.write(JSON.stringify({ version: VERSION, ...check() }));
