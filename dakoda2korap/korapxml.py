"""Serialization of KorAP-XML layer files.

Sigle conventions follow what korapxmltool expects: a text with sigle
``CORPUS/DOC/TEXT`` has the docid ``CORPUS_DOC.TEXT`` and lives under
``CORPUS/DOC/TEXT/`` in the zip. korapxmltool turns ``_`` and ``.`` in a docid
back into ``/``, so none of the three parts may contain them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from xml.sax.saxutils import escape, quoteattr

KORAP_NS = "http://ids-mannheim.de/ns/KorAP"
TEI_NS = "http://www.tei-c.org/ns/1.0"
XML_DECL = '<?xml version="1.0" encoding="UTF-8"?>\n'


@dataclass(frozen=True)
class Sigle:
    corpus: str
    doc: str
    text: str

    def __post_init__(self):
        for part in (self.corpus, self.doc, self.text):
            if not part or re.search(r"[_./\s]", part):
                raise ValueError(f"Invalid sigle part {part!r}: must not be empty or contain _ . / or whitespace")

    @property
    def docid(self) -> str:
        return f"{self.corpus}_{self.doc}.{self.text}"

    @property
    def path(self) -> str:
        return f"{self.corpus}/{self.doc}/{self.text}"

    @property
    def i5_text_sigle(self) -> str:
        return f"{self.corpus}/{self.doc}.{self.text}"


def sigle_part(value: str) -> str:
    """Make a string usable as a sigle part by replacing forbidden characters with '-'."""
    return re.sub(r"[_./\s]+", "-", value.strip())


def raw_text(docid: str, text: str) -> str:
    return f'{XML_DECL}<raw_text xmlns="{KORAP_NS}" docid="{docid}"><text>{escape(text)}</text></raw_text>'


def layer(docid: str, spans: list[str]) -> str:
    return (
        f'{XML_DECL}<layer xmlns="{KORAP_NS}" docid="{docid}" version="KorAP-0.4">'
        f'<spanList>{"".join(spans)}</spanList></layer>'
    )


def token_span(i: int, begin: int, end: int) -> str:
    return f'<span id="t_{i}" from="{begin}" to="{end}"/>'


def struct_span(i: int, begin: int, end: int, name: str, level: int) -> str:
    return (
        f'<span id="s{i}" from="{begin}" to="{end}" l="{level}">'
        f'<fs xmlns="{TEI_NS}" type="struct"><f name="name">{escape(name)}</f></fs></span>'
    )


def morpho_span(i: int, begin: int, end: int, features: dict[str, str]) -> str:
    fs = "".join(f"<f name={quoteattr(k)}>{escape(v)}</f>" for k, v in features.items() if v)
    return (
        f'<span id="t_{i}" from="{begin}" to="{end}">'
        f'<fs xmlns="{TEI_NS}" type="lex"><f name="lex"><fs>{fs}</fs></f></fs></span>'
    )


def dependency_span(i: int, begin: int, end: int, label: str, head_begin: int, head_end: int) -> str:
    return (
        f'<span id="n_{i}" from="{begin}" to="{end}">'
        f'<rel label={quoteattr(label)}><span from="{head_begin}" to="{head_end}"/></rel></span>'
    )


def constituency_span(i: int, begin: int, end: int, label: str) -> str:
    return (
        f'<span id="c_{i}" from="{begin}" to="{end}">'
        f'<fs xmlns="{TEI_NS}" type="node"><f name="const">{escape(label)}</f></fs></span>'
    )
