"""What a field fix may change in the Windows runner: the inside of one step, by a few forms that touch nothing on a host.

The runner is one PowerShell file that runs with full rights, and PowerShell can do anything in a line, in many ways of
writing. So nothing is searched for. A changed step is walked beside the step of the release, word by word: every word is
the release's, in its place, or it belongs to one of the forms below. What fits no form is refused, whatever it means.

  another text after -match, -notmatch, -replace, -split, and after -Filter outside of a condition; -ErrorAction of a Get-... command,
  -OperationTimeoutSec of Get-CimInstance; a smaller limit of Walk and EventRows;
  another value of a cell of Row @{ ... }, or one more cell;
  a statement of its own: a variable the runner does not have, Row, Write-Error, if, foreach, try, continue, return;
  Where-Object, Sort-Object or Select-Object -First behind a list the release asks for;
  try { ... } catch { ... } or if (...) { ... } around statements of the release that hold no check of a path.

The values in these forms are read from variables, texts and numbers, and from the listed classes by Get-CimInstance. Of a
variable of the release only what the step reports already may be reported: it also holds what is kept back on purpose.
Nothing in them opens a path, starts a program, sets a property or calls a method that is not listed.
"""
from __future__ import annotations

import difflib
import re

from . import core

HEAD = re.compile(r"(?m)^  function (win-[a-z]+)\b")
GUARDS = ("Near", "Here", "Times", "HashOf", "FileRow", "Walk", "Stop-Step")
# what may not stand in statements of the release that a fix puts into a block of its own
HELD = {w.lower() for w in GUARDS} | {"throw", "function", "continue", "return", "break", "xmlresolver", "param", "eventrows", "isdomaincontroller"}
TEXT_AFTER = {"-match", "-notmatch", "-replace", "-split", "-filter"}
COMPARE = {"-" + c + w for w in "eq ne gt lt ge le match notmatch like notlike in notin contains notcontains split".split() for c in ("", "c", "i")} | {
    "-and", "-or", "-xor", "-join", "-band"}
TYPES = {"string", "int", "int64", "long", "uint32", "uint64", "bool", "double"}
METHODS = {"trim", "trimend", "trimstart", "tolower", "toupper", "startswith", "endswith", "contains", "substring", "indexof", "split", "tostring"}
ERRORS = {"stop", "silentlycontinue", "continue"}
# Classes that only tell what the system holds. Others start an installer, ask a domain, reach a host or read whole disks.
CLASSES = {c.lower() for c in """Win32_OperatingSystem Win32_ComputerSystem Win32_BIOS Win32_NetworkAdapterConfiguration Win32_NetworkAdapter Win32_Service Win32_SystemDriver
Win32_Share Win32_LogicalDisk Win32_LogonSession Win32_IP4RouteTable Win32_TimeZone MSFT_NetTCPConnection
MSFT_NetUDPEndpoint MSFT_NetRoute MSFT_NetIPAddress MSFT_NetNeighbor""".split()}
SPACES = {"'root/cimv2'", "'root/standardcimv2'"}
# Members that no fix reads: they hold whole command lines, documents and values, passwords among them.
KEPT_BACK = {"commandline", "password", "outerxml", "innerxml", "innertext", "xml", "value", "data", "query"}
ORDINARY = {"name", "caption", "description", "state", "status", "type", "version", "id", "index", "count", "length", "enabled", "startmode"}
OF_AN_ERROR = {"exception", "message", "fullyqualifiederrorid"}
OPEN, SHUT = ("(", "$(", "@(", "[", "{", "@{"), (")", "]", "}")
# Names that mean something to PowerShell itself.
TAKEN = {"args", "input", "this", "host", "home", "pid", "pwd", "error", "matches", "ofs", "profile", "stacktrace", "myinvocation", "lastexitcode", "foreach", "switch", "sender", "event",
         "eventargs", "eventsubscriber", "shellid", "executioncontext", "nestedpromptlevel", "errorview", "outputencoding", "formatenumerationlimit", "isglobal", "true", "false", "null", "env"}
WORD = re.compile(r"""#[^\n]*|'(?:[^']|'')*'|\$\{[^}]*\}|\$(?:\w+:)?\w+|\$[?$^]|\$\(|@\{|@\(|\d+(?:\.\d+)?(?!\w)|-[A-Za-z]\w*|[A-Za-z_]\w*(?:-\w+)*|::|\+=|-=|\+\+|--|[^\s]""")
PLAIN_TEXT = re.compile(r"""'(?:[^']|'')*'|"[^"`$]*"\Z""")
FILLED_TEXT = re.compile(r'''"(?:[^"`$]|\$(\w+)(?![\w:])|\$\(\$(\w+)(?:\.\w+)*\))*"\Z''')
IN_TEXT = re.compile(r"\$\((\$\w+(?:\.\w+)*)\)|(\$\w+)")
WORDLIKE = re.compile(r"[\w'\"$]|-[A-Za-z]")


def slow(pattern: str, most: int = 3) -> bool:
    """A pattern with a repeated group, or many repeats, can run for hours, and nothing stops it."""
    return bool(re.search(r"\)[*+{]", pattern)) or len(re.findall(r"[*+]|\{\d+,", pattern)) > most


def cut(runner: bytes) -> tuple:
    """(what stands before the steps, [(name, text)], what stands after them)."""
    text = runner.decode("ascii", "replace")
    heads = list(HEAD.finditer(text))
    end = text.find("\n}\n#endregion", heads[-1].start()) + 1 if heads else 0
    if not end:
        raise core.Refused("the runner has no library of steps")
    marks = [m.start() for m in heads] + [end]
    return text[:marks[0]], [(m.group(1), text[a:b]) for m, a, b in zip(heads, marks, marks[1:])], text[end:]


def quoted(text: str, at: int) -> int:
    """Where a text in double quotes that begins at a place ends; what $( ) holds in it may have quotes of its own."""
    i = at + 1
    while i < len(text):
        if text[i] == "`":
            i += 1
        elif text[i] == '"':
            if text[i + 1:i + 2] != '"':
                return i + 1
            i += 1
        elif text.startswith("$(", i):
            deep, i = 1, i + 2
            while i < len(text) and deep:
                if text[i] == '"':
                    i = quoted(text, i) - 1
                elif text[i] == "'":
                    i = text.find("'", i + 1)
                    if i < 0:
                        break
                deep += {"(": 1, ")": -1}.get(text[i], 0)
                i += 1
            if deep:
                break
            continue
        i += 1
    raise core.Refused("a text in a changed step does not end")


class Word(str):
    """A word with the space before it ('', ' ' or a line end) and its line."""
    gap, line = "", 0


def words(text: str) -> list:
    out, i, line = [], 0, 1
    while True:
        gap = re.compile(r"\s*").match(text, i).group(0)
        i += len(gap)
        line += gap.count("\n")
        if i >= len(text):
            return out
        end = quoted(text, i) if text[i] == '"' else WORD.match(text, i).end()
        w = Word(text[i:end])
        w.gap, w.line = "\n" if "\n" in gap else " " if gap else "", line
        out.append(w)
        line += w.count("\n")
        i = end


def chains(run: list) -> set:
    """Every $name.Name.Name of some words, in small letters; a method and what stands behind [ is no part of it."""
    out = set()
    for i, x in enumerate(run):
        if re.fullmatch(r"\$\w+", x):
            j, text = i + 1, str(x)
            while run[j:j + 1] == ["."] and re.match(r"[A-Za-z_]", "".join(run[j + 1:j + 2])) and run[j + 2:j + 3] != ["("]:
                text += "." + run[j + 1]
                j += 2
            out.add(text.lower())
        elif x[:1] == '"':
            out |= {(a or b).lower() for a, b in IN_TEXT.findall(x)}
    return out


class Old:
    """The step of the release, with what each place in it is."""

    def __init__(self, text: str):
        self.words = w = words(text)
        self.places = {"begin": set(), "end": set(), "loop": set(), "if": set(), "catch": set(), "limit": set(), "option": set()}  # where a statement may begin; what closes a block; what stands in a loop, a condition, a catch; numbers that end a list; behind a Get-... command
        self.pipe_end = set()                                   # where a list of a command that only reads ends: ( Get-... ) and ( Walk ... )
        self.cells, self.row_end = {}, set()                    # first word of a cell's value -> the word behind it; where a Row table ends
        self.names = {x[1:].lower() for x in w if re.fullmatch(r"\$\w+", x)}
        self.names |= {n.lower() for x in w if x[:1] == '"' for n in re.findall(r"\$\(?\$?(\w+)", x)}
        self.uses_matches = "matches" in self.names
        stack, before = [], {}
        for i, x in enumerate(w):
            top = stack[-1][0] if stack else ""
            last = w[i - 1] if i else ""
            if top == "block" and x.lower() not in ("{", "else", "elseif", "catch", "finally") and (last == ";" or last == "{" and stack[-1][1] == i - 1 or x.gap == "\n" and (last[:1] in "#'\"$})" or re.match(r"\w", last))):
                self.places["begin"].add(i)
            if top == "block" and x == "}" and last not in ("|", ","):
                self.places["end"].add(i)
            if any(s[2] for s in stack):
                self.places["loop"].add(i)
            if any(s[3] in ("if", "elseif", "while") for s in stack if s[0] == "round"):
                self.places["if"].add(i)
            if any(s[0] == "block" and s[3] == "catch" for s in stack):
                self.places["catch"].add(i)
            if x in ("Walk", "EventRows") or re.match(r"Get-\w", x):
                j, deep = i + 1, 0
                while j < len(w) and (deep or w[j] not in (")", "}", ";", "|") and w[j].gap != "\n"):
                    deep += 1 if w[j] in OPEN else -1 if w[j] in SHUT else 0
                    if not deep and x[:4] != "Get-" and w[j].gap == " " and re.fullmatch(r"\d+", w[j]):
                        self.places["limit"].add(j)
                    j += 1
                if x[:4] == "Get-" and j < len(w) and w[j] in (")", "|"):
                    self.places["option"].add((j, x == "Get-CimInstance"))
            if x in OPEN:
                kind, loop = {"{": "block", "@{": "table"}.get(x, "round"), False
                if x == "@{" and last == "Row" and x.gap == " ":
                    kind = "row"
                if x == "{" and last == ")":
                    head = before.get(i - 1, "")
                    kind, loop = "clauses" if head == "switch" else "block", head in ("foreach", "while")
                stack.append((kind, i, loop, last))
            elif x in SHUT:
                if not stack:
                    raise core.Refused("a bracket of the release cannot be read")
                kind, at, _loop, head = stack.pop()
                before[i] = head
                if x == ")" and w[at] in ("(", "@(") and re.match(r"Get-\w|Walk\Z", w[at + 1]):
                    self.pipe_end.add(i)
                if kind == "row":
                    self.row_end.add(i)
        # what the step reads of its variables; what of it stands in a table it reports; what is the whole value of a cell there
        self.known, self.shown, self.alone, stack = chains(w), set(), set(), []
        for i, x in enumerate(w):
            if x in OPEN:
                stack.append(x)
            elif x in SHUT:
                stack.pop()
            elif "@{" in stack:
                if stack[-1] == "@{" and w[i - 1] == "=" and w[i + 1] in (";", "}") and x[:1] == "$":
                    self.alone.add(str(x).lower())
                self.shown |= {c for c in chains(w[i:i + 12]) if c.startswith(str(x).lower())} if x[:1] == "$" else chains([x])
        for end in self.row_end:                                # the cells of each Row table
            start = self.partner(end)
            i = start + 1
            while i < end:
                j, deep = i, 0
                while j < end and (deep or w[j] != ";"):
                    deep += 1 if w[j] in OPEN else -1 if w[j] in SHUT else 0
                    j += 1
                if j > i + 2 and w[i + 1] == "=":
                    self.cells[i + 2] = j
                i = j + 1

    def partner(self, end: int) -> int:
        deep = 0
        for i in range(end, -1, -1):
            deep += 1 if self.words[i] in SHUT else -1 if self.words[i] in OPEN else 0
            if not deep:
                return i
        return 0

    def may_be_wrapped(self, a: int, b: int, alone: bool) -> bool:
        """Statements that hold no check of a path, and set nothing that is used outside of them. alone: one statement in try sets what it set before."""
        run = self.words[a:b]
        if a == b or any(x.lower() in HELD for x in run) or any(h in x.lower() for x in run if x[:1] == '"' for h in ("$(near", "$(here", "stop-step")):
            return False
        deep, ends = 0, 0
        for n, x in enumerate(run):
            ends += not deep and n > 0 and n < len(run) - 1 and (x == ";" or a + n in self.places["begin"])
            deep += 1 if x in OPEN else -1 if x in SHUT else 0
            if deep < 0:
                return False
        if deep:
            return False
        if alone and not ends:
            return True
        outside = {n.lower() for x in self.words[:a] + self.words[b:] for n in re.findall(r"\$\{?(?:\w+:)?(\w+)", x)}
        for i, x in enumerate(run):
            if x in ("=", "+=", "-=", "++", "--") or x == "in":
                j = i - 1
                while j >= 0 and run[j] not in (";", "{", "}", "@{") and not (run[j].gap == "\n" and j < i - 1):
                    if re.match(r"\$\w", run[j]) and run[j][1:].lower() in outside:
                        return False
                    j -= 1
                if j >= 0 and re.match(r"\$\w", run[j]) and run[j][1:].lower() in outside:
                    return False
        return True


class Walk:
    """The changed step beside the step of the release."""

    def __init__(self, old: Old, text: str, taken: set):
        self.old, self.new, self.taken = old, words(text), taken
        self.far, self.seen = 0, set()
        self.asking, self.caught, self.kept = False, False, set()   # in a condition; in a catch of the fix; what the cell that is replaced reads
        self.made = {w[1:].lower() for i, w in enumerate(self.new) if re.fullmatch(r"\$[A-Za-z][A-Za-z0-9]{0,15}", w) and self.free(w[1:].lower())}

    def free(self, name: str) -> bool:
        return name not in self.taken and name not in TAKEN and not re.match(r"ps|maximum", name) and not name.endswith("preference")

    def at(self, j: int) -> str:
        self.far = max(self.far, min(j, len(self.new) - 1))
        return self.new[j] if j < len(self.new) else ""

    def gap(self, j: int) -> str:
        return self.new[j].gap if j < len(self.new) else "\n"

    def clean(self, j: int, k: int) -> int:
        """k, when the words of a form stand as they were read: a line ends only behind ; { and a block, and two words have a space between them."""
        for i in range(j + 1, k):
            w, last = self.new[i], self.new[i - 1]
            if w.gap == "\n" and not (last in (";", "{") or last == "}" and re.match(r"[A-Za-z$}]", w)):
                return 0
            if w.gap == "" and WORDLIKE.match(w) and WORDLIKE.match(last):
                return 0
        return k

    # ---------- the forms; each gives the place behind what it read, or 0

    def allowed(self, chain: str, whole: bool = False) -> bool:
        """Whether a fix may read this: a variable with its members. whole: the thing itself, not its text."""
        name, *members = chain.lower().lstrip("$").split(".")
        chain = ".".join(["$" + name] + members)
        if chain in self.kept:
            return True
        if set(members) & KEPT_BACK:
            return False
        if name in ("null", "true", "false"):
            return not members
        if name == "_":
            return self.asking or self.caught and set(members) <= OF_AN_ERROR
        if name in self.made:
            return True
        if name not in self.old.names:
            return False
        if not members and whole:
            return chain in self.old.alone
        return chain in self.old.shown or bool(members) and set(members) <= ORDINARY or self.asking and chain in self.old.known and bool(members)

    def variable(self, j):
        """$name with .Name, [value] and the listed methods behind it."""
        if not re.fullmatch(r"\$\w+", self.at(j)):
            return 0
        k, chain = j + 1, self.at(j)
        while self.at(k) == "." and self.gap(k) == self.gap(k + 1) == "" and re.fullmatch(r"[A-Za-z_]\w*", self.at(k + 1)) and self.at(k + 2) not in ("(", "{"):
            chain += "." + self.at(k + 1)
            k += 2
        # in a condition it may be asked whether there is anything, or just this, and no more
        there = self.asking and k == j + 1 and self.at(j)[1:].lower() in self.old.names and (self.at(k) in ("-eq", "-ne") or self.at(k) in (")", "-and", "-or")) and (
            self.new[j - 1] in ("(", "!", "-not", "-and", "-or") or self.new[j - 2] == "$null" and self.new[j - 1] in ("-eq", "-ne"))
        if not there and not self.allowed(chain, True) or self.at(k) == "[" and self.gap(k) == "" and self.at(j)[1:].lower() not in self.made:
            return 0
        return self.behind(k)

    def behind(self, j):
        while self.gap(j) == "":
            if self.at(j) == "." and self.gap(j + 1) == "" and re.fullmatch(r"[A-Za-z_]\w*", self.at(j + 1)):
                if self.at(j + 2) in ("(", "{"):
                    if self.at(j + 1).lower() not in METHODS or self.at(j + 2) != "(" or self.gap(j + 2) != "":
                        return 0
                    k = j + 3
                    if self.at(k) != ")":
                        k = self.value(k)
                    if not k or self.at(k) != ")":
                        return 0
                    j = k + 1
                elif self.at(j + 1).lower() in KEPT_BACK:
                    return 0
                else:
                    j += 2
            elif self.at(j) == "[":
                k = self.value(j + 1)
                if not k or self.at(k) != "]":
                    return 0
                j = k + 1
            else:
                break
        return j

    def one(self, j):
        w = self.at(j)
        if w in ("(", "@("):
            if w == "@(" and self.at(j + 1) == ")":
                return j + 2
            k = self.asked(j + 1)
            return self.behind(k + 1) if k and self.at(k) == ")" else 0
        if w == "[" and self.at(j + 1).lower() in TYPES and self.at(j + 2) == "]" and self.gap(j + 1) == self.gap(j + 2) == self.gap(j + 3) == "":
            return self.one(j + 3) if self.at(j + 3) != "[" else 0
        if w == "!" or w.lower() == "-not":
            return self.one(j + 1) if w == "!" or self.gap(j + 1) == " " else 0
        if re.fullmatch(r"\d+", w):
            return j + 1 if self.gap(j + 1) != "" or self.at(j + 1) in (")", ";", ",", "]", "}") else 0
        return self.text(j) or self.variable(j)

    def text(self, j):
        w = self.at(j)
        if PLAIN_TEXT.fullmatch(w):
            return j + 1
        if FILLED_TEXT.fullmatch(w) and all(self.allowed(a or b) for a, b in IN_TEXT.findall(w)):
            return j + 1
        return 0

    def value(self, j):
        j = self.one(j)
        while j:
            w = self.at(j).lower()
            if w == ",":
                j = self.one(j + 1)
            elif w in COMPARE or w in ("+", "-", "/", "%"):
                if self.gap(j) != " " or self.gap(j + 1) != " " or "match" in w and self.old.uses_matches:
                    return 0
                if re.search("match|split", w) and (not PLAIN_TEXT.fullmatch(self.at(j + 1)) or slow(self.at(j + 1))):
                    return 0
                j = self.one(j + 1)
            else:
                break
        return j

    def asked(self, j):
        """A value, Iso of one, or a listed class; with Where-Object, Sort-Object and Select-Object -First behind it."""
        w = self.at(j)
        if w == "Iso" and self.gap(j + 1) == " ":
            j = self.variable(j + 1) if self.at(j + 1) != "(" else self.one(j + 1)
        elif w == "Get-CimInstance":
            j = self.question(j)
        else:
            j = self.value(j)
        return self.filters(j)

    def filters(self, j):
        while j and self.at(j) == "|":
            w = self.at(j + 1)
            if w == "Where-Object" and self.at(j + 2) == "{" and self.gap(j + 2) == " ":
                before, self.asking = self.asking, True
                k = self.value(j + 3)
                self.asking = before
                j = k + 1 if k and self.at(k) == "}" else 0
            elif w == "Sort-Object" and re.fullmatch(r"[A-Za-z]\w*", self.at(j + 2)) and self.gap(j + 2) == " ":
                j += 3
            elif w == "Select-Object" and self.at(j + 2) == "-First" and re.fullmatch(r"\d{1,6}", self.at(j + 3)):
                j += 4
            else:
                return 0
        return j

    def option(self, j):
        """-ErrorAction WORD or -OperationTimeoutSec N."""
        if self.gap(j) != " " or self.gap(j + 1) != " ":
            return 0
        a, b = self.at(j).lower(), self.at(j + 1)
        return j + 2 if a == "-erroraction" and b.lower() in ERRORS or a == "-operationtimeoutsec" and re.fullmatch(r"[1-9]\d{0,2}", b) and int(b) <= 300 else 0

    def question(self, j):
        if self.at(j + 1).lower() not in CLASSES or self.gap(j + 1) != " ":
            return 0
        j += 2
        while self.gap(j) == " " and self.at(j)[:1] == "-":
            w = self.at(j).lower()
            if w == "-namespace" and self.at(j + 1).lower() in SPACES or w == "-filter" and PLAIN_TEXT.fullmatch(self.at(j + 1)):
                j += 2
            elif w == "-property":
                j += 2
                while self.at(j) == "," and re.fullmatch(r"[A-Za-z]\w*", self.at(j + 1)):
                    j += 2
                if not re.fullmatch(r"[A-Za-z]\w*", self.at(j - 1)):
                    return 0
            else:
                j = self.option(j)
                if not j:
                    return 0
        return j

    def block(self, j, loop):
        """{ statements of these forms }"""
        if self.at(j) != "{":
            return 0
        j += 1
        while self.at(j) != "}":
            j = self.statement(j, loop)
            if not j:
                return 0
        return j + 1

    def catch(self, j, loop):
        """catch { ... } behind a try of the fix."""
        before, self.caught = self.caught, True
        k = self.block(j + 1, loop) if self.at(j) == "catch" else 0
        self.caught = before
        return k

    def statement(self, j, loop):
        """One whole statement with what ends it."""
        k = self.bare(j, loop)
        if k and self.at(k) == ";":
            return k + 1
        return k if k and (self.at(k) == "}" or self.gap(k) == "\n") else 0

    def bare(self, j, loop):
        w = self.at(j)
        if w == "continue" and loop or w == "return":
            return j + 1
        if w[:1] == "$" and w[1:].lower() in self.made:
            if self.at(j + 1) == "++":
                return j + 2
            return self.asked(j + 2) if self.at(j + 1) in ("=", "+=") and self.gap(j + 1) == " " else 0
        if w == "Row" and self.at(j + 1) == "@{" and self.gap(j + 1) == " ":
            j += 2
            while True:
                j = self.cell(j)
                if not j or self.at(j) == "}":
                    return j and j + 1
                if self.at(j) != ";":
                    return 0
                j += 1
        if w == "Write-Error" and self.gap(j + 1) == " ":
            return self.text(j + 1)
        if w == "if" and self.at(j + 1) == "(":
            k = self.condition(j + 1)
            k = k and self.block(k, loop)
            while k and self.at(k) == "elseif":
                k = self.condition(k + 1)
                k = k and self.block(k, loop)
            return self.block(k + 1, loop) if k and self.at(k) == "else" else k
        if w == "foreach" and self.at(j + 1) == "(" and self.at(j + 2)[1:].lower() in self.made and self.at(j + 3) == "in":
            k = self.asked(j + 4)
            return self.block(k + 1, True) if k and self.at(k) == ")" else 0
        if w == "try":
            k = self.block(j + 1, loop)
            return k and self.catch(k, loop)
        return 0

    def condition(self, j):
        before, self.asking = self.asking, True
        k = self.asked(j + 1) if self.at(j) == "(" else 0
        self.asking = before
        return k + 1 if k and self.at(k) == ")" else 0

    def cell(self, j):
        return self.asked(j + 2) if re.fullmatch(r"[a-z_]\w*", self.at(j)) and self.at(j + 1) == "=" else 0

    def whole(self) -> str:
        """What a form alone does not show: a cell named twice, and variables of the fix that grow from each other."""
        new, stack, needs = self.new, [], {}
        for i, w in enumerate(new):
            if w in OPEN:
                stack.append((w, set()))
            elif w in SHUT and stack:
                stack.pop()
            elif stack and stack[-1][0] == "@{" and new[i + 1:i + 2] == ["="] and re.match(r"[\w']", w):
                key = w.strip("'").lower()
                if key in stack[-1][1]:
                    return "the cell %s stands twice in a table" % key
                stack[-1][1].add(key)
            if w[:1] == "$" and w[1:].lower() in self.made and new[i + 1:i + 2] in (["="], ["+="], ["in"]):
                j, deep = i + 2, 0
                while j < len(new) and (deep > 0 or new[j] not in (";", ")", "}") and new[j].gap != "\n"):
                    deep += 1 if new[j] in OPEN else -1 if new[j] in SHUT else 0
                    j += 1
                whole = [a or b for x in new[i + 2:j] if x[:1] == '"' for a, b in IN_TEXT.findall(x)] + [x for n, x in enumerate(new[i + 2:j], i + 2) if new[n + 1:n + 2] != ["."]]
                if sum(1 for x in whole if x[:1] == "$" and x[1:].lower() in self.made) > 1:
                    return "$%s holds variables of the fix more than once and may grow without an end" % w[1:]
                needs.setdefault(w[1:].lower(), set()).update({c[1:].split(".")[0] for c in chains(new[i + 2:j])} & self.made)
        for name in needs:
            seen, todo = set(), list(needs[name])
            while todo:
                n = todo.pop()
                if n == name:
                    return "$%s is made from itself and may grow without an end" % name
                if n not in seen:
                    seen.add(n)
                    todo += needs.get(n, ())
        return ""

    # ---------- the walk

    def follow(self) -> bool:
        """Whether a way leads through both steps to the end. A state: place in the old, place in the new, the blocks opened around the old."""
        todo = [(0, 0, ())]
        old, places = self.old.words, self.old.places
        while todo:
            state = todo.pop()
            if state in self.seen:
                continue
            self.seen.add(state)
            if len(self.seen) > 200000:
                raise core.Refused("the change is too large to be read")
            i, j, opened = state
            if i == len(old) and j == len(self.new):
                if not opened:
                    return True
                continue
            if j >= len(self.new):
                continue
            w, loop = self.at(j), i in places["loop"]
            if i in places["end"] and w != ";" and (self.gap(j) == "\n" or self.new[j - 1] == ";") or w == ";" and self.gap(j) != "\n" and (i in places["end"] or i in places["begin"] and old[i].gap == "\n"):
                k = self.clean(j, self.statement(j + (w == ";"), loop))        # a line more before the block closes, or "...; statement" at the end of a line
                if k:
                    todo.append((i, k, opened))
            if j and (i in places["begin"] or opened and opened[-1][1] == i) and (self.gap(j) == "\n" or self.new[j - 1] in (";", "{")):
                k = self.clean(j, self.statement(j, loop))
                if k:
                    todo.append((i, k, opened))
                if w == "try" and self.at(j + 1) == "{":
                    todo.append((i, j + 2, opened + (("try", i),)))
                if w == "if" and self.at(j + 1) == "(":
                    k = self.clean(j, self.condition(j + 1))
                    if k and self.at(k) == "{":
                        todo.append((i, k + 1, opened + (("if", i),)))
            if opened and w == "}" and self.old.may_be_wrapped(opened[-1][1], i, opened[-1][0] == "try") and (i in places["begin"] or i < len(old) and old[i] == "}"):
                kind, k = opened[-1][0], j + 1
                if kind == "try":
                    k = self.clean(j, self.catch(k, loop))
                elif self.at(k) == "else":
                    k = self.clean(j, self.block(k + 1, loop))
                if k and self.at(k) == ";":
                    todo.append((i, k + 1, opened[:-1]))
                if k and (self.gap(k) == "\n" or self.at(k) == "}"):
                    todo.append((i, k, opened[:-1]))
            if i in self.old.pipe_end and w == "|":
                k = self.gap(j) != "\n" and self.clean(j, self.filters(j))
                if k and self.at(k) == ")":
                    todo.append((i, k, opened))
            if i in self.old.row_end and w == ";":
                k = self.clean(j, self.cell(j + 1))
                if k:
                    todo.append((i, k, opened))
            if i + 2 in self.old.cells:
                k = self.clean(j, self.cell(j))
                if k and self.at(k) == ";":
                    todo.append((i, k + 1, opened))
            if i in self.old.cells:
                self.kept = chains(old[i:self.old.cells[i]])
                k = self.gap(j) == old[i].gap and self.clean(j, self.asked(j))
                self.kept = set()
                if k and self.at(k) in (";", "}"):
                    todo.append((self.old.cells[i], k, opened))
            if i >= 2 and old[i - 2] == "Get-CimInstance" and re.match(r"\w", old[i - 1]):
                k = self.clean(j, self.option(j))
                if k:
                    todo.append((i, k, opened))
            for cim in (False, True):
                if (i, cim) in places["option"] and (cim or self.at(j).lower() == "-erroraction"):
                    k = self.clean(j, self.option(j))
                    if k:
                        todo.append((i, k, opened))
            if i < len(old):
                last = old[i - 1].lower() if i else ""
                same = w == old[i] and (self.gap(j) == old[i].gap or w == "}" and old[i].gap and self.gap(j))
                # behind ; and { it is the same whether a word stands on this line or on the next; behind } it is not: there it could be an argument
                same = same or w == old[i] and i in places["begin"] and self.gap(j) != "" and j and self.new[j - 1] in (";", "{")
                other = last in TEXT_AFTER and self.gap(j) == old[i].gap and PLAIN_TEXT.fullmatch(old[i]) and PLAIN_TEXT.fullmatch(w)
                if last == "-filter" and i in places["if"]:     # there it asks whether a service runs already, before a question that would start it
                    other = False
                if other and (i in places["catch"] or slow(w, max(3, len(re.findall(r"[*+]", old[i])) + 1))):     # in a catch it tells what is absent from what failed
                    other = False
                other = other or i in places["limit"] and self.gap(j) == " " and re.fullmatch(r"[1-9]\d*", w) and int(w) <= int(old[i])
                other = other or last == "-erroraction" and self.gap(j) == old[i].gap and w.lower() in ERRORS
                if same or other:
                    todo.append((i + 1, j + 1, opened))
        return False


def gate(name: str, old: str, new: str, taken: set) -> None:
    """Refuse a changed step in which a word is neither the release's nor part of a form."""
    way = Walk(Old(old), new, taken)
    fault = way.whole()
    if fault:
        raise core.Refused("%s: %s; no field fix may use that" % (name, fault))
    if not way.follow():
        w = way.new[way.far]
        line = new.split("\n")[w.line - 1].strip()
        raise core.Refused("%s, line %d of the step, near '%s': %s ... is not the release's and is none of the forms a field fix may use (references/packages.md); it is corrected by a release"
                           % (name, w.line, core.escape(str(w)[:40]), core.escape(line[:100])))


def runner_change(old: bytes, new: bytes) -> dict:
    """What changed in the runner, step by step. Everything outside the steps is the release's, byte for byte."""
    if any(b != 10 and not 32 <= b <= 126 for b in new):
        raise core.Refused("the runner holds a byte that is no printable ASCII and no line end")
    before, a, after = cut(old)
    before2, b, after2 = cut(new)
    if (before, after, [n for n, _t in a]) != (before2, after2, [n for n, _t in b]):
        raise core.Refused("a field fix changes only the inside of the steps (function win-...); the rest decides what is started, written and checked, and is corrected by a release")
    out = {"regions": [], "guards": [], "added": [], "removed": [], "checks": [], "status": False, "quiet": []}
    taken = {n.lower() for n in re.findall(r"\$\{?(?:\w+:)?(\w+)", old.decode("ascii", "replace"))}
    for (name, x), (_n, y) in zip(a, b):
        if x == y:
            continue
        gate(name, x, y, taken)
        diff = list(difflib.unified_diff(x.split("\n"), y.split("\n"), lineterm="", n=0))[2:]
        plus, minus = [d[1:] for d in diff if d[:1] == "+"], [d[1:] for d in diff if d[:1] == "-"]
        out["regions"].append(name)
        out["added"] += plus
        out["removed"] += minus
        out["checks"] += [m for m in minus if re.search(r"\b(?:if|Write-Error|catch|%s)\b" % "|".join(GUARDS), m)]
        # what makes a fault silent or leaves something out is told by itself
        for form, word in ((r"(?i)SilentlyContinue", "SilentlyContinue"), (r"\bcatch\b", "catch"), (r"\breturn\b", "return"), (r"\bcontinue\b", "continue"), (r"\bif\b", "if"),
                           (r"\bWhere-Object\b", "Where-Object"), (r"\bSelect-Object\b", "Select-Object")):
            if len(re.findall(form, y)) > len(re.findall(form, x)):
                out["quiet"].append((name, word))
                out["status"] = True
        for after, word in ((TEXT_AFTER, "a pattern or filter was changed"), (None, "a limit was lowered")):
            before_after = []
            for text in (x, y):
                o = Old(text)
                before_after.append([str(w) for i, w in enumerate(o.words) if (i in o.places["limit"] if after is None else i and o.words[i - 1].lower() in after)])
            if before_after[0] != before_after[1]:
                out["quiet"].append((name, word))
                out["status"] = True
    return out


def table_change(cols: list, a: list, b: list, most: int) -> list:
    """[(row, cell, old, new)]: a fix gives a step another time limit, and nothing else in the table."""
    if [r["id"] for r in a] != [r["id"] for r in b]:
        raise core.Refused("a field fix of the Windows kit adds, drops and moves no row")
    out = []
    for x, y in zip(a, b):
        for c in cols:
            if x[c] == y[c]:
                continue
            if c != "deadline":
                raise core.Refused("row %s, cell %s: a fix of the Windows kit changes only deadline" % (x["id"], c))
            if not (re.fullmatch(r"[1-9]\d{0,2}", y[c]) and int(y[c]) <= most):
                raise core.Refused("row %s: a deadline is 1 to %d seconds" % (x["id"], most))
            out.append((x["id"], c, x[c], y[c]))
    return out
