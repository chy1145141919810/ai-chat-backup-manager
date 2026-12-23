"""Two-character slices of Chinese, Japanese and Korean text for the search index.

The trigram index cannot match words of two characters, which are very common in Chinese.
Every pair of neighbouring CJK characters becomes one token instead, so looking up a
two-character word is an exact match on that token.

Changing `cjk_bigrams` invalidates stored entries: it needs a migration that rebuilds
`messages_cjk_fts`.
"""

from __future__ import annotations

import re

_CJK = (
    "\u3005-\u3007\u3041-\u3096\u30a1-\u30fa\u30fc"  # iteration marks and kana
    "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"  # common Han characters
    "\uac00-\ud7a3"  # Hangul
    "\U00020000-\U0002ee5d\U00030000-\U000323af"  # rare Han characters
)
_RUN = re.compile(f"[{_CJK}]{{2,}}")
_PAIR = re.compile(f"[{_CJK}]{{2}}")


def cjk_bigrams(text: str) -> str:
    """Return the distinct pairs in ``text``, separated by spaces."""
    pairs = {run[i : i + 2] for run in _RUN.findall(text) for i in range(len(run) - 1)}
    return " ".join(sorted(pairs))


def is_cjk_pair(term: str) -> bool:
    return _PAIR.fullmatch(term) is not None
