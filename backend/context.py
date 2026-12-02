"""Read-only inputs for one session: parsed artwork, spec, email."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .models import Element, Panel, ParsedArtwork, Spec
from .parser import norm_ws, parse_artwork
from .spec import load_spec


@lru_cache(maxsize=8)
def _artwork(path: str, mtime: float) -> ParsedArtwork:
    return parse_artwork(path)


@lru_cache(maxsize=8)
def _spec(path: str, mtime: float) -> Spec:
    return load_spec(path)


def split_sentences(text: str) -> list[str]:
    """Email -> sentences. Keeps quoted text intact ("...fins!" does not end a sentence)."""
    text = norm_ws(text)
    out, buf, in_q = [], "", False
    for i, ch in enumerate(text):
        buf += ch
        if ch == '"':
            in_q = not in_q
        if ch in ".!?" and not in_q and (i + 1 == len(text) or text[i + 1] == " "):
            out.append(buf.strip())
            buf = ""
    if buf.strip():
        out.append(buf.strip())
    return out


@dataclass
class Context:
    artwork: ParsedArtwork
    spec: Spec
    email: str
    elements: dict[str, Element] = field(default_factory=dict)
    sentences: list[str] = field(default_factory=list)

    @classmethod
    def load(cls, artwork_path: str, spec_path: str, email: str) -> "Context":
        a = _artwork(str(artwork_path), Path(artwork_path).stat().st_mtime)
        s = _spec(str(spec_path), Path(spec_path).stat().st_mtime)
        ctx = cls(a, s, email)
        ctx.elements = {e.id: e for e in a.elements}
        # greeting lines like "Hi team," are not instructions
        ctx.sentences = [x for x in split_sentences(re.sub(r"^\s*(hi|hello|dear)[^,]*,", "", email, flags=re.I))]
        return ctx

    def panel(self, pid: str) -> Panel | None:
        return next((p for p in self.artwork.panels if p.id == pid), None)
