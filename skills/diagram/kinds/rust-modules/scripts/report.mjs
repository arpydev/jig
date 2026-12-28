// @ts-check
import { changeName, edgeKey, escape, unmet } from "../../../scripts/graph.mjs";

/** @import { Finding, Graph, Item, Kind, Mark } from "../../../scripts/graph.mjs" */
/** @typedef {{ file: string, line: number, commit: string, lines: [number, string][] }} Source */
/** @typedef {{ kind: Kind, item: Item, mark: Mark, word?: Finding["word"] }} Change */

const SAID = { missing: "missing", extra: "unexpected" };

/** @param {Item} item */
const idOf = (item) => ("from" in item ? edgeKey(item) : item.id);

/**
 * @param {Graph} proof
 * @param {Finding[]} findings
 * @returns {Change[]}
 */
function plannedAndMade(proof, findings) {
  const off = new Set(findings.map((f) => `${f.kind} ${f.id}`));
  const matched = /** @type {[Kind, Item[]][]} */ ([["node", proof.nodes], ["edge", proof.edges]]).flatMap(
    ([kind, items]) => items
      .filter((item) => item.mark !== "unchanged" && !off.has(`${kind} ${idOf(item)}`))
      .map((item) => ({ kind, item, mark: item.mark })));
  return [...findings, ...matched];
}

/**
 * @param {Graph} proof
 * @param {Graph} plan
 * @param {Finding[]} findings
 */
function drawMismatches(proof, plan, findings) {
  for (const { kind, id, item } of findings) {
    const items = /** @type {Item[]} */ (kind === "node" ? proof.nodes : proof.edges);
    let drawn = items.find((i) => idOf(i) === id);
    if (!drawn) items.push(drawn = { ...item });
    drawn.mark = "mismatch";
    if ("from" in drawn) {
      for (const end of [drawn.from, drawn.to]) {
        const node = plan.nodes.find((n) => n.id === end);
        if (node && !proof.nodes.some((n) => n.id === end)) proof.nodes.push({ ...node, mark: "unchanged" });
      }
    }
  }
}

/**
 * @param {{ id: string, label: string, source: Source }} link
 * @param {number} at
 */
function sourceSection({ id, label, source }, at) {
  const lines = source.lines.map(([line, text]) => {
    const cited = line === source.line;
    const shown = escape(`${cited ? ">" : " "} ${line}  ${text}`);
    return cited ? `<mark>${shown}</mark>` : shown;
  });
  return `<section id="${id}" tabindex="-1" aria-labelledby="${id}-title">
<h3 id="${id}-title">${escape(label)}</h3>
<pre>${lines.join("\n")}</pre>
<p><a href="#change-${at}">Back to the change</a></p>
</section>`;
}

/**
 * @param {Change} change
 * @param {number} at
 */
function entry(change, at) {
  const name = `${change.mark} ${changeName(change.kind, change.item)}`;
  const said = change.word ? `${SAID[change.word]} ${name}` : name;
  const sources = /** @type {{ sources?: Source[] }} */ (change.item).sources ?? [];
  const links = sources.map((source, n) => ({
    id: `source-${at}-${n}`,
    label: `${name}: ${source.file} line ${source.line} at ${source.commit.slice(0, 7)}`,
    source,
  }));
  const anchors = links.map((l) => `<br><a href="#${l.id}">${escape(l.label)}</a>`).join("");
  const mark = change.word ? "mismatch" : change.mark;
  return {
    item: `<li id="change-${at}" tabindex="-1" data-mark="${mark}">${escape(said)}${anchors}</li>`,
    sections: links.map((l) => sourceSection(l, at)),
  };
}

/**
 * @param {Graph} proof
 * @param {Graph} plan
 * @param {{ unverified?: string, unchecked?: string[] }} facts
 */
export function modulesReport(proof, plan, facts) {
  const findings = facts.unverified ? [] : unmet(plan, proof);
  const entries = plannedAndMade(proof, findings).map(entry);
  drawMismatches(proof, plan, findings);
  const unchecked = facts.unchecked ?? [];
  const none = facts.unverified ? "" : "<p>No differences.</p>";
  const list = entries.length ? `<ul class="differences">\n${entries.map((e) => e.item).join("\n")}\n</ul>` : none;
  return {
    drawing: "The changed modules and dependencies; the list under the drawing says each change in words",
    html: [
      facts.unverified ? `<p><strong>Unverified: ${escape(facts.unverified)}</strong></p>` : "",
      list,
      `<p>${unchecked.length ? `Crates not checked: ${escape(unchecked.join(", "))}.` : "Every crate was checked."}</p>`,
      ...entries.flatMap((e) => e.sections),
    ].filter(Boolean).join("\n"),
  };
}
