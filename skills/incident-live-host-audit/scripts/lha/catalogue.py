"""Message catalogues: every sentence a person reads on a sheet, a card or in the findings.

assets/catalogues/<lang>.<part>.tsv has the columns key and text. Codes, ids, status
words and what must be typed or seen on a terminal are never translated and
never come from here.
"""
from __future__ import annotations

import os
import re

from . import core

LANGUAGES = ("th", "en")


class Catalogue:
    def __init__(self, lang: str):
        if lang not in LANGUAGES:
            raise core.Environment("no message catalogue for language %r" % lang)
        self.lang = lang
        self.text = {}
        folder = os.path.join(core.ASSETS, "catalogues")
        parts = sorted(n for n in os.listdir(folder) if n.startswith(lang + ".") and n.endswith(".tsv"))
        for name in parts:
            for r in core.read_tsv(os.path.join(folder, name)):
                if r["key"] in self.text:
                    raise core.Environment("the catalogues of %s hold %s twice" % (lang, r["key"]))
                self.text[r["key"]] = r["text"]

    def __call__(self, key: str, **values) -> str:
        if core.OS == "windows" and key + ".win" in self.text:
            key += ".win"                                  # says less or something else there; what it leaves out is not asked for
            values = {k: v for k, v in values.items() if "{%s}" % k in self.text[key]}
        if key not in self.text:
            raise core.Environment("catalogue %s has no text for %s" % (self.lang, key))
        want = set(re.findall(r"\{(\w+)\}", self.text[key]))
        if want != set(values):
            raise core.Environment("text %s takes %s, got %s" % (key, sorted(want), sorted(values)))
        return re.sub(r"\{(\w+)\}", lambda m: core.escape(str(values[m.group(1)])), self.text[key])
