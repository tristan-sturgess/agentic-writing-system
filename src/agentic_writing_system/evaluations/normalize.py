"""Normalized comparison for names, titles, and quoted phrases.

Case, accents, punctuation, and extra whitespace do not count. An edit
distance is not used: short names collide at one character.
"""

from __future__ import annotations

import re
import unicodedata

_MARKS = re.compile(r"\s+")
_PUNCT = re.compile(r"[^\w\s]", flags=re.UNICODE)


def normalize_text(value: str) -> str:
    """The form two strings are compared in.

    Unicode casefold, accents stripped, punctuation dropped, whitespace
    collapsed. ``Mara``, ``MARA``, and ``Mara.`` match. ``Mara`` and
    ``Maria`` do not.
    """
    folded = unicodedata.normalize("NFKD", value).casefold()
    stripped = "".join(ch for ch in folded if not unicodedata.combining(ch))
    no_punct = _PUNCT.sub("", stripped)
    return _MARKS.sub(" ", no_punct).strip()
