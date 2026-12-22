import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { search } from "../src/lib/search.ts";

const built = fileURLToPath(new URL("../dist/search.json", import.meta.url));
const entries = JSON.parse(fs.readFileSync(built, "utf8"));
const urls = (query, n = 5) => search(entries, query).slice(0, n).map((h) => h.href.split(":~:")[0]);

test("the built index has the entry shape the dialog reads", () => {
  assert.ok(entries.length > 20);
  for (const e of entries) assert.deepEqual(Object.keys(e).sort(), ["heading", "id", "page", "text", "url"]);
});

test("an empty query lists each page's opening, with no section entries", () => {
  const hits = search(entries, "");
  assert.ok(hits.length > 5);
  assert.ok(hits.every((h) => h.entry.heading === "" && h.href === h.entry.url));
});

test("a skill name finds that skill's page first", () => {
  assert.equal(search(entries, "grill-me")[0].entry.url, "/skills/grill-me/");
});

test("the guide's install section is a top hit for install", () => {
  assert.ok(urls("install", 3).some((u) => u === "/guide/#install" || u === "/guide/#start-here"));
});

test("the unreleased section is found by its name", () => {
  assert.ok(urls("unreleased", 3).includes("/guide/#jig-20-unreleased"));
});

test("a body match links to its section with a text fragment", () => {
  const hit = search(entries, "smoke test").find((h) => h.entry.url === "/guide/");
  assert.ok(hit.href.startsWith("/guide/#"));
  assert.match(hit.href, /:~:text=/);
});

test("every word must match somewhere, and nothing matches nonsense", () => {
  assert.deepEqual(search(entries, "zzqxjv"), []);
  assert.deepEqual(search(entries, "install zzqxjv"), []);
});

test("snippets escape markup and mark the match", () => {
  const hits = search([{ url: "/p/", page: "P", heading: "", id: "", text: "a <b> install & more" }], "install");
  assert.equal(hits[0].snippet, "a &lt;b&gt; <mark>install</mark> &amp; more");
});

test("results are capped at thirty", () => {
  const many = Array.from({ length: 31 }, (_, i) => ({ url: `/p${i}/`, page: "P", heading: "", id: "", text: "word" }));
  assert.equal(search(many, "word").length, 30);
});
