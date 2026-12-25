"""Read the runner as tokens, for lint_kit.py. This is no shell parser.

The runner is written so that a tokeniser can check it: one simple command per
line, functions at top level only, no here-document. read() gives the simple
commands with their place, the redirections, the case labels and every
expansion with its quoting; what it cannot place it reports as an oddity, and
the lint fails on any oddity.
"""
from __future__ import annotations

import re

KEYWORDS = frozenset("if then else elif fi while until do done { } ! time".split())
OPERATORS = ("<<<", "<<-", "<(", ">(", "&&", "||", ";;", "<<", ">>", "<&", ">&", "<>", ">|", "&>", ";", "&", "|", "(", ")", "<", ">", "\n")
REDIRECTIONS = frozenset(("<", ">", ">>", "<&", ">&", "<>", ">|", "&>", "<<", "<<-", "<<<"))
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\[(?:[^\[\]]|\[[^\]]*\])*\])?\+?=")


class Command:
    """One simple command."""

    def __init__(self, line, func, region):
        self.line, self.func, self.region = line, func, region
        self.words, self.assigns, self.redirs = [], [], []     # raw text of each; redirs: (operator, number, target)
        self.condition = False       # in the test of if, while, until, or left of && or ||
        self.after = ""              # the operator before it: && || or ""
        self.before = ""             # the operator behind it
        self.sub = 0                 # depth of $( )
        self.group = 0               # depth of ( )
        self.arms = ()               # the labels of the case arms it stands in

    @property
    def name(self):
        return self.words[0] if self.words else ""


class Expansion:
    """place: word, test or assign. splits: it stands in a for list, behind set -- or in name=( ... )."""

    def __init__(self, line, text, quoted, place, func, splits):
        self.line, self.text, self.quoted, self.place, self.func, self.splits = line, text, quoted, place, func, splits


class Text:
    def __init__(self):
        self.commands, self.expansions, self.labels, self.tests = [], [], [], []   # labels: (line, func, [labels], depth); tests: (line, func, raw text of [[ ]])
        self.functions, self.regions, self.oddities, self.strings = [], [], [], []  # functions: (name, line); regions: (line, name, kind)
        self.arith = []                                                             # (line, func, text)
        self.loops = []                                                             # (line, func, name) of for


# ----------------------------------------------------------------- tokens

class _Scan:
    """Characters to tokens. A word keeps its raw text; its parts are found again with parts()."""

    def __init__(self, text, out, line=1):
        self.t, self.i, self.line, self.out = text, 0, line, out

    def tokens(self, stop=""):
        """[(kind, text, line, glued)]: kind is word, op or comment; stops behind a `)` that closes the caller's $( )."""
        out, depth = [], 0
        while self.i < len(self.t):
            c = self.t[self.i]
            if c in " \t":
                self.i += 1
                continue
            if self.t.startswith("\\\n", self.i):
                self.i += 2
                self.line += 1
                continue
            if c == "#":
                end = self.t.find("\n", self.i)
                end = len(self.t) if end < 0 else end
                out.append(("comment", self.t[self.i:end], self.line, False))
                self.i = end
                continue
            op = next((o for o in OPERATORS if self.t.startswith(o, self.i)), "")
            if op:
                if op == "(":
                    depth += 1
                if op == ")":
                    if stop and depth == 0:
                        self.i += 1
                        return out
                    depth -= 1
                out.append(("op", op, self.line, self.i > 0 and self.t[self.i - 1] not in " \t\n"))
                self.i += len(op)
                if op == "\n":
                    self.line += 1
                continue
            start, line = self.i, self.line
            self.word()
            out.append(("word", self.t[start:self.i], line, False))
        if stop:
            self.out.oddities.append((self.line, "a $( ) that does not end"))
        return out

    def word(self):
        while self.i < len(self.t):
            c = self.t[self.i]
            if c in " \t\n;&|<>()":
                # an extended test may hold ( ) and < >; the lint reads those words apart
                return
            self.part(False)

    def part(self, quoted):
        """One character, or one quoted or expanded piece."""
        t, c = self.t, self.t[self.i]
        if c == "\\":
            if t[self.i + 1:self.i + 2] == "\n":
                self.line += 1
            self.i += 2
        elif c == "'" and not quoted:
            self.quote("'")
        elif c == '"' and not quoted:
            self.i += 1
            while self.i < len(t) and t[self.i] != '"':
                self.part(True)
            self.i += 1
        elif t.startswith("$'", self.i) and not quoted:
            self.i += 2
            while self.i < len(t) and t[self.i] != "'":
                self.i += 2 if t[self.i] == "\\" else 1
            self.i += 1
        elif t.startswith("$((", self.i):
            self.arith()
        elif t.startswith("$(", self.i):
            self.i += 2
            self.tokens(stop=")")
        elif t.startswith("${", self.i):
            self.i += 2
            while self.i < len(t) and t[self.i] != "}":
                self.part(quoted and t[self.i] != '"')
            self.i += 1
        else:
            if c == "\n":
                self.line += 1
            self.i += 1

    def quote(self, mark):
        end = self.t.find(mark, self.i + 1)
        if end < 0:
            self.out.oddities.append((self.line, "a quote that does not end"))
            end = len(self.t) - 1
        self.line += self.t.count("\n", self.i, end)
        self.i = end + 1

    def arith(self):
        depth, self.i = 0, self.i + 3
        while self.i < len(self.t):
            c = self.t[self.i]
            if c == "(":
                depth += 1
            elif c == ")":
                if depth == 0:
                    self.i += 2 if self.t.startswith("))", self.i) else 1
                    return
                depth -= 1
            elif c == "\n":
                self.line += 1
            self.i += 1


def pieces(raw: str) -> list:
    """[(kind, text, quoted)] of one word: literal, single, double, var, sub, arith."""
    out, i, quoted = [], 0, False

    def add(kind, text):
        if text:
            out.append((kind, text, quoted))

    while i < len(raw):
        c = raw[i]
        if c == '"':
            quoted = not quoted
            i += 1
        elif c == "'" and not quoted:
            end = raw.find("'", i + 1)
            add("single", raw[i + 1:end])
            i = end + 1
        elif raw.startswith("$'", i) and not quoted:
            j = i + 2
            while j < len(raw) and raw[j] != "'":
                j += 2 if raw[j] == "\\" else 1
            add("single", raw[i + 2:j])
            i = j + 1
        elif c == "\\":
            add("double" if quoted else "escaped", raw[i:i + 2])
            i += 2
        elif raw.startswith("$((", i) or raw.startswith("$(", i) or raw.startswith("${", i):
            scan = _Scan(raw, Text())
            scan.i = i
            scan.part(quoted)
            kind = "arith" if raw.startswith("$((", i) else "sub" if raw.startswith("$(", i) else "var"
            add(kind, raw[i:scan.i])
            i = scan.i
        elif c == "$" and i + 1 < len(raw) and (raw[i + 1].isalnum() or raw[i + 1] in "_?#@*$!-"):
            m = _NAME.match(raw, i + 1)
            j = m.end() if m else i + 2
            add("var", raw[i:j])
            i = j
        else:
            add("double" if quoted else "literal", c)
            i += 1
    joined = []
    for kind, text, q in out:
        if joined and kind in ("literal", "double") and joined[-1][0] == kind and joined[-1][2] == q:
            joined[-1] = (kind, joined[-1][1] + text, q)
        else:
            joined.append((kind, text, q))
    return joined


def literal(raw: str):
    """The word as the shell passes it, or None where something in it is expanded."""
    got = pieces(raw)
    if any(k in ("var", "sub", "arith") for k, _, _ in got):
        return None
    return "".join(t[1:] if k == "escaped" else t for k, t, _ in got)


# --------------------------------------------------------------- commands

def read(source: str) -> Text:
    out = Text()
    for n, ln in enumerate(source.split("\n"), 1):
        if ln.startswith("#@"):
            m = re.fullmatch(r"#@region ([a-z]+) ([a-z]+)", ln)
            out.regions.append((n, m.group(1), m.group(2)) if m else (n, ln, ""))
    _commands(_Scan(source, out).tokens(), out, _Place(out))
    return out


class _Place:
    def __init__(self, out):
        self.out, self.func, self.braces, self.sub, self.arms = out, "", 0, 0, ()

    def region(self, line):
        return next((name for n, name, _ in reversed(self.out.regions) if n <= line), "")


def _commands(tokens: list, out: Text, place: _Place) -> None:
    """Fill commands, labels, tests and functions from the tokens of one shell text."""
    tokens = [t for t in tokens if t[0] != "comment"]
    i, fresh, after, group, cases, words = 0, True, "", 0, [], []
    condition = 0                    # inside the test of if, while, until
    cmd = None

    def close(op):
        nonlocal cmd
        if cmd is not None:
            cmd.before = op
            cmd.condition = cmd.condition or op in ("&&", "||")
            out.commands.append(cmd)
            for w in cmd.words + [a for a in cmd.assigns] + [r[2] for r in cmd.redirs]:
                _expansions(w, out, cmd, place)
        cmd = None

    def begin(line):
        nonlocal cmd
        if cmd is None:
            cmd = Command(line, place.func, place.region(line))
            cmd.after, cmd.condition, cmd.group = after, condition > 0, group
            cmd.sub, cmd.arms = place.sub, place.arms + tuple(c["labels"] for c in cases)
        return cmd

    while i < len(tokens):
        kind, text, line, glued = tokens[i]
        if cases and cases[-1]["state"] == "labels":             # behind `in` or `;;`
            if text == "esac":
                cases.pop()
                fresh, i = False, i + 1
                continue
            if text == ")":
                out.labels.append((line, place.func, list(cases[-1]["labels"]), len(cases)))
                cases[-1]["labels"] = tuple(cases[-1]["labels"])
                cases[-1]["state"], fresh, after = "body", True, ""
            elif kind == "word":
                cases[-1]["labels"].append(text)
            elif text not in ("|", "\n", "("):
                out.oddities.append((line, "a case label that is not read"))
            i += 1
            continue
        if kind == "op":
            if text in REDIRECTIONS:
                number = ""
                c = begin(line)
                if c.words and glued and c.words[-1].isdigit() and tokens[i - 1][1] == c.words[-1]:
                    number = c.words.pop()
                target = tokens[i + 1][1] if i + 1 < len(tokens) and tokens[i + 1][0] == "word" else ""
                if not target:
                    out.oddities.append((line, "a redirection without a target"))
                c.redirs.append((text, number, target))
                i += 2
                fresh = not (c.words or c.assigns) and fresh
                continue
            if text in ("<(", ">("):
                out.oddities.append((line, "a process substitution"))
            if text == "(":
                nxt = tokens[i + 1][1] if i + 1 < len(tokens) else ""
                if cmd is not None and glued and len(cmd.words) == 1 and nxt == ")" and _NAME.fullmatch(cmd.words[0]):
                    place.func = cmd.words[0]                    # name() {
                    out.functions.append((place.func, line))
                    if group or place.braces or cases:
                        out.oddities.append((line, "a function that is not at top level"))
                    cmd, i, fresh, after = None, i + 2, True, ""
                    continue
                last = "" if cmd is None else cmd.words[-1] if cmd.name in ("local", "export") else cmd.assigns[-1] if cmd.assigns and not cmd.words else ""
                if glued and last.endswith("="):
                    depth, j = 1, i + 1                          # name=( ... )
                    while j < len(tokens) and depth:
                        depth += {"(": 1, ")": -1}.get(tokens[j][1] if tokens[j][0] == "op" else "", 0)
                        if depth and tokens[j][0] == "word":
                            cmd.assigns.append(tokens[j][1])
                        j += 1
                    i = j
                    continue
                if nxt == "(" and fresh:
                    out.oddities.append((line, "an arithmetic command (( ))"))
                close("(")
                group += 1
                fresh, after = True, ""
            elif text == ")":
                close(")")
                group -= 1
                if group < 0:
                    out.oddities.append((line, "a ) without its ("))
                    group = 0
                fresh = False
            elif text == ";;":
                close(";;")
                if not cases:
                    out.oddities.append((line, "a ;; outside a case"))
                else:
                    cases[-1].update(state="labels", labels=[])
                fresh, after = True, ""
            else:                                                 # ; & && || | newline
                had = cmd is not None
                close(text)
                # a line end right behind && or || goes on with it
                after = text if text in ("&&", "||", "|") else after if text == "\n" and not had else ""
                fresh = True
            i += 1
            continue
        # a word
        if fresh and text in KEYWORDS:
            if text in ("if", "elif", "while", "until"):
                condition += 1
            elif text in ("then", "do"):
                condition = max(0, condition - 1)
            elif text == "{":
                place.braces += 1
            elif text == "}":
                place.braces -= 1
                if place.braces == 0:
                    place.func = ""
            fresh = text not in ("fi", "done", "}")
            after = ""
            i += 1
            continue
        if fresh and text == "case":
            j = i + 1
            while j < len(tokens) and tokens[j][1] != "in":
                j += 1
            subject = tokens[i + 1][1]
            c = Command(line, place.func, place.region(line))
            _expansions(subject, out, c, place)
            cases.append({"state": "labels", "labels": []})
            i = j + 1
            continue
        if fresh and text == "for":
            out.loops.append((line, place.func, tokens[i + 1][1]))
            c = begin(line)
            c.words.append("for")
            i += 1
            fresh = False
            continue
        if fresh and text == "[[":
            j = i + 1
            while j < len(tokens) and tokens[j][1] != "]]":
                j += 1
            body = [t[1] for t in tokens[i + 1:j]]
            out.tests.append((line, place.func, body))
            c = begin(line)
            c.words += ["[["] + body + ["]]"]
            i, fresh = j + 1, False
            continue
        c = begin(line)
        if fresh and not c.words and _ASSIGN.match(text):
            c.assigns.append(text)
        else:
            c.words.append(text)
            fresh = False
        i += 1
    close("")
    if cases:
        out.oddities.append((tokens[-1][2] if tokens else 0, "a case that does not end"))


def _expansions(raw: str, out: Text, cmd: Command, place: _Place) -> None:
    """Every expansion of one word, and the commands inside its $( )."""
    # local x=$1 is an assignment too; the elements of name=( ... ) are words
    is_assign = bool(_ASSIGN.match(raw)) and (raw in cmd.assigns or cmd.name in ("local", "export", "readonly"))
    where = "assign" if is_assign else "test" if cmd.words[:1] == ["[["] else "word"
    for kind, text, quoted in pieces(raw):
        if kind in ("literal", "double", "single"):
            out.strings.append((cmd.line, place.func or cmd.func, kind, text, cmd))
        if kind not in ("var", "sub", "arith"):
            continue
        splits = cmd.name == "for" or cmd.words[:2] == ["set", "--"] or raw in cmd.assigns and not is_assign
        out.expansions.append(Expansion(cmd.line, text, quoted, where, cmd.func, splits))
        if kind == "arith":
            out.arith.append((cmd.line, cmd.func, text[3:-2]))
        if kind == "sub":
            inner = _Place(out)
            inner.func, inner.sub, inner.arms, inner.braces = cmd.func, place.sub + 1, cmd.arms, 1
            _commands(_Scan(text[2:-1], out, cmd.line).tokens(), out, inner)
