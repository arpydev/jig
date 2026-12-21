export type Entry = { url: string; page: string; heading: string; id: string; text: string };
export type Hit = { entry: Entry; score: number; href: string; snippet: string };

export const escape = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

const escapeRegExp = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

export function textFragment(text: string, at: number, length: number): string {
  const start = text.lastIndexOf(" ", at) + 1;
  let end = text.indexOf(" ", at + length);
  if (end < 0) end = text.length;
  const words = text.slice(start, end).replace(/[^\p{L}\p{N}]+$/u, "");
  return `:~:text=${encodeURIComponent(words).replace(/-/g, "%2D")}`;
}

export function snippet(text: string, terms: string[], at: number): string {
  const from = Math.max(0, text.lastIndexOf(" ", Math.max(0, at - 50)) + 1);
  const piece = text.slice(from, from + 140);
  let html = escape(piece);
  for (const t of terms) html = html.replace(new RegExp(`(${escapeRegExp(escape(t))})`, "gi"), "<mark>$1</mark>");
  return (from > 0 ? "…" : "") + html + (from + 140 < text.length ? "…" : "");
}

export function search(entries: Entry[], query: string): Hit[] {
  const terms = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!terms.length) {
    return entries.filter((e) => !e.heading).map((entry) => ({ entry, score: 0, href: entry.url, snippet: escape(entry.text.slice(0, 120)) }));
  }
  const phrase = terms.join(" ");
  const out: Hit[] = [];
  for (const entry of entries) {
    const page = entry.page.toLowerCase();
    const heading = entry.heading.toLowerCase();
    const text = entry.text.toLowerCase();
    if (entry.heading && !terms.some((t) => heading.includes(t) || text.includes(t))) continue;
    if (!terms.every((t) => page.includes(t) || heading.includes(t) || text.includes(t))) continue;
    let score = 0;
    for (const t of terms) {
      if (!entry.heading && page.includes(t)) score += page.startsWith(t) || page.startsWith(`/${t}`) ? 12 : 8;
      if (heading.includes(t)) score += 6;
      if (text.includes(t)) score += new RegExp(`\\b${escapeRegExp(t)}\\b`).test(text) ? 2 : 1;
    }
    if (heading.includes(phrase)) score += 6;
    if (terms.length > 1 && text.includes(phrase)) score += 4;

    let href = entry.url + (entry.id ? `#${entry.id}` : "");
    const inText = text.indexOf(terms.find((t) => text.includes(t)) ?? "\0");
    const headingMatch = terms.some((t) => heading.includes(t));
    if (!headingMatch && inText >= 0 && (entry.heading || !page.includes(terms[0]))) {
      const at = text.includes(phrase) ? text.indexOf(phrase) : inText;
      href += (entry.id ? "" : "#") + textFragment(entry.text, at, text.includes(phrase) ? phrase.length : terms[0].length);
    } else if (headingMatch && !entry.id) {
      href += `#:~:text=${encodeURIComponent(entry.heading).replace(/-/g, "%2D")}`;
    }
    out.push({ entry, score, href, snippet: inText >= 0 ? snippet(entry.text, terms, inText) : escape(entry.text.slice(0, 120)) });
  }
  return out.sort((a, b) => b.score - a.score).slice(0, 30);
}
