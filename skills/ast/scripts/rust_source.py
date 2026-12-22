"""Read what a Rust file writes: its tokens, `use` leaves and items. Names resolve elsewhere (extract_rust.py).

read(data) takes the file's bytes and returns a Source. Columns are byte offsets, as in a SCIP index.
"""
import re
from collections import namedtuple

Token = namedtuple("Token", "text line start word")
Leaf = namedtuple("Leaf", "path alias glob public")
Item = namedtuple("Item", "keyword name public at")
Condition = namedtuple("Condition", "text start end")
Source = namedtuple("Source", "tokens leaves items used scopes conditions paths")

LEXER = re.compile(r"""
    (?P<skip>\s+|//[^\n]*)
  | (?P<block>/\*)
  | (?P<raw>(?:b|c)?r(?P<hashes>\#*)".*?"(?P=hashes))
  | (?P<string>(?:b|c)?"(?:\\.|[^"\\])*")
  | (?P<char>b?'(?:\\(?:u\{[^}]*\}|x..|.)|[^\\'\n\x80-\xff]|[\xc2-\xf4][\x80-\xbf]{1,3})')
  | (?P<lifetime>'\w+)
  | (?P<word>(?:r\#)?[A-Za-z_\x80-\xff][\w\x80-\xff]*)
  | (?P<number>\d[\w]*)
  | (?P<mark>::|->|=>|.)
""", re.VERBOSE | re.DOTALL | re.ASCII)
BLOCK_EDGE = re.compile(r"/\*|\*/")
ITEMS = {"fn", "struct", "enum", "union", "trait", "type", "const", "static", "mod", "macro_rules"}
KEYWORDS = {"as", "async", "await", "break", "const", "continue", "dyn", "else", "enum", "extern", "fn", "for", "if",
            "impl", "in", "let", "loop", "match", "mod", "move", "mut", "pub", "ref", "return", "static", "struct",
            "trait", "type", "unsafe", "use", "where", "while", "yield"}
MODIFIERS = {"unsafe", "async", "extern", "default", "const"}
CLOSER = {"(": ")", "[": "]", "{": "}", "<": ">"}
TO_SEMICOLON = {"let", "const", "static", "type", "use"}
SPACED = {",": ", ", "=": " = "}


def block_end(text, at):
    depth = 0
    for edge in BLOCK_EDGE.finditer(text, at):
        depth += 1 if edge.group() == "/*" else -1
        if not depth:
            return edge.end()
    return len(text)


def tokenize(text):
    tokens, at, line, line_start = [], 0, 0, 0
    while at < len(text):
        found = LEXER.match(text, at)
        end = block_end(text, at) if found.lastgroup == "block" else found.end()
        if found.lastgroup not in ("skip", "block"):
            tokens.append(Token(found.group(), line, at - line_start, found.lastgroup == "word"))
        breaks = text.count("\n", at, end)
        if breaks:
            line += breaks
            line_start = text.rindex("\n", at, end) + 1
        at = end
    return tokens


def closing(tokens, at):
    """The index after the bracket that closes the one at `at`."""
    opener, depth = tokens[at].text, 0
    for i in range(at, len(tokens)):
        depth += (tokens[i].text == opener) - (tokens[i].text == CLOSER[opener])
        if not depth:
            return i + 1
    return len(tokens)


def text_at(tokens, at):
    return tokens[at].text if 0 <= at < len(tokens) else ""


def covered_kind(tokens, at):
    """The keyword of the item or statement at `at`, "" for anything else, and the brackets to skip over in it."""
    head = visibility(tokens, at)[1] if text_at(tokens, at) == "pub" else at
    keyword, after = text_at(tokens, head), text_at(tokens, head + 1)
    if after == ":":
        return "", "([{<"
    if keyword == "const" and after in ITEMS | MODIFIERS:
        keyword = "fn"
    return (keyword if keyword in KEYWORDS else ""), "([{"


def covered_end(tokens, at):
    """The index after what an attribute before `at` covers: an item, statement, field, variant, arm or argument."""
    keyword, openers = covered_kind(tokens, at)
    while at < len(tokens):
        text = tokens[at].text
        if text in openers:
            at = closing(tokens, at)
            if text == "{" and keyword not in TO_SEMICOLON:
                return at
        elif text in (")", "]", "}"):
            return at
        elif text == ";" or (text == "," and not keyword):
            return at + 1
        else:
            at += 1
    return at


def block_end_after(tokens, at):
    """The index of the brace that ends the block `at` is in."""
    while at < len(tokens) and tokens[at].text != "}":
        at = closing(tokens, at) if tokens[at].text == "{" else at + 1
    return at


def given_paths(attribute):
    """The files a `#[path = "..."]` or `#[cfg_attr(..., path = "...")]` names, then None when it may name none."""
    found = [written(value).split('"')[1] for name, mark, value in zip(attribute, attribute[1:], attribute[2:])
             if (name.text, mark.text) == ("path", "=") and '"' in value.text]
    return found + [None] if found and attribute[0].text == "cfg_attr" else found


def without_attributes(tokens):
    """The tokens outside attributes, the index of each item a `#[macro_export]` stands before, what each `cfg` covers
    and the files the attributes before an index give a module there."""
    kept, exported, cfgs, paths, at = [], set(), [], {}, 0
    while at < len(tokens):
        opener = at + (2 if text_at(tokens, at + 1) == "!" else 1)
        if tokens[at].text == "#" and text_at(tokens, opener) == "[":
            end = closing(tokens, opener)
            if any(t.text == "macro_export" for t in tokens[opener:end]):
                exported.add(len(kept))
            if text_at(tokens, opener + 1) == "cfg":
                text = "".join(SPACED.get(t.text, written(t)) for t in tokens[opener + 3:end - 2])
                cfgs.append((text, len(kept), block_end_after if opener == at + 2 else covered_end))
            if text_at(tokens, opener + 1) in ("path", "cfg_attr"):
                paths.setdefault(len(kept), []).extend(given_paths(tokens[opener + 1:end]))
            at = end
        else:
            kept.append(tokens[at])
            at += 1
    return kept, exported, [Condition(text, start, end(kept, start)) for text, start, end in cfgs], paths


def use_tree(tokens, at, prefix, public):
    """The leaves of the use tree starting at `at`, and the index after it."""
    path, alias = list(prefix), None
    while at < len(tokens):
        token = tokens[at]
        if token.text == "{":
            return use_group(tokens, at + 1, path, public)
        if token.text == "*":
            return [Leaf(path + [token], None, True, public)], at + 1
        if token.text == "as":
            alias, at = tokens[at + 1] if at + 1 < len(tokens) else None, at + 2
        elif token.word:
            path.append(token)
            at += 1
        elif token.text == "::":
            at += 1
        else:
            break
    return ([Leaf(path, alias, False, public)] if len(path) > len(prefix) else []), at


def use_group(tokens, at, path, public):
    leaves = []
    while at < len(tokens) and tokens[at].text not in ("}", ";"):
        if tokens[at].text == ",":
            at += 1
            continue
        found, after = use_tree(tokens, at, path, public)
        leaves += found
        at = max(after, at + 1)
    return leaves, at + 1


def visibility(tokens, at):
    """Whether the `pub` at `at` shows the item to other files, and the index after it."""
    if text_at(tokens, at + 1) == "(" and text_at(tokens, at + 2) in ("crate", "super", "self", "in"):
        return tokens[at + 2].text != "self", closing(tokens, at + 1)
    return True, at + 1


def item_at(tokens, at, public):
    """The item whose keyword is at `at`, or None: `const fn` is a modifier, `fn(u32)` a type."""
    keyword = tokens[at].text
    name = at + 1
    if keyword == "macro_rules" or (keyword == "static" and text_at(tokens, name) == "mut"):
        name += 1
    if keyword not in ITEMS or name >= len(tokens) or not tokens[name].word:
        return None
    if tokens[name].text in KEYWORDS or tokens[name].text == "_":
        return None
    return Item(keyword, tokens[name], public, name)


def read(data):
    tokens, exported, cfgs, named = without_attributes(tokenize(data.decode("latin-1")))
    leaves, items, used, scopes, paths = [], [], set(), set(), {}
    at = depth = 0
    public, path = False, None
    while at < len(tokens):
        text = tokens[at].text
        public, path = public or at in exported, named.get(at, path)
        if text == "pub":
            public, end = visibility(tokens, at)
            scopes.update(range(at, end))
            at = end
            continue
        if text == "use" and text_at(tokens, at + 1) != "<":
            found, end = use_tree(tokens, at + 1, [], public and not depth)
            leaves += found
            used.update(range(at, end))
            at = end
        else:
            item = item_at(tokens, at, public and not depth)
            if item:
                items.append(item)
                paths[item.at], path = path or [None], None
            depth += (text == "{") - (text == "}")
            at += 1
        public = public and (text in MODIFIERS or text.startswith('"'))
    return Source(tokens, leaves, items, used, scopes, cfgs, paths)


def condition(source, at):
    """The `cfg` written around the token at `at`, or None."""
    found = [c.text for c in source.conditions if c.start <= at < c.end]
    return f"all({', '.join(found)})" if len(found) > 1 else next(iter(found), None)


def parameter_names(tokens, at):
    """The names the `<...>` at `at` declares, not those its bounds use."""
    end, names = closing(tokens, at) - 1, set()
    at += 1
    while at < end:
        if tokens[at].text in ("<", "(", "["):
            at = closing(tokens, at)
            continue
        if tokens[at].word and tokens[at - 1].text in ("<", ",", "const"):
            names.add(tokens[at].text)
        at += 1
    return names


def type_parameters(source):
    """Each item or `impl` that declares type parameters, as the indexes it covers and their names."""
    tokens = source.tokens
    starts = [(i.at - 1, i.at + 1) for i in source.items] + [(at, at + 1) for at, t in enumerate(tokens) if t.text == "impl"]
    return [(start, covered_end(tokens, start), parameter_names(tokens, at)) for start, at in starts if text_at(tokens, at) == "<"]


def is_call(source, at):
    """Whether the name at `at` is called: `name(` or `name::<T>(`."""
    tokens = source.tokens
    after = at + 1
    if text_at(tokens, after) == "::" and text_at(tokens, after + 1) == "<":
        after = closing(tokens, after + 1)
    return text_at(tokens, after) == "(" and text_at(tokens, at - 1) not in ("fn", "$")


def written(token):
    return token.text.removeprefix("r#").encode("latin-1").decode("utf-8", "replace")
