"""I5-style header.xml files built from DAKODA metadata.

korapxmltool reads standard fields (titles, sigles) from I5 elements and any
additional fields from ``<xenoData><meta type=... name=...>``.
"""

from __future__ import annotations

from enum import Enum
from xml.sax.saxutils import escape, quoteattr

from dakoda.metadata import MetaData

from .korapxml import XML_DECL, Sigle

NOT_SET = {"", "notAvailable", "notApplicable", "None"}


def _value(v) -> str:
    if isinstance(v, Enum):
        v = v.value
    return "" if v is None else str(v).strip()


def _xeno(fields: list[tuple[str, str, str]]) -> str:
    metas = "".join(
        f"<meta type={quoteattr(t)} name={quoteattr(n)}>{escape(v)}</meta>"
        for t, n, v in fields
        if v not in NOT_SET
    )
    return f"<xenoData>{metas}</xenoData>" if metas else ""


def corpus_header(corpus_sigle: str, title: str) -> str:
    return (
        f'{XML_DECL}<idsHeader type="corpus" pattern="allesaußerZtg/Zschr" version="1.0" TEIform="teiHeader">'
        f"<fileDesc><titleStmt><korpusSigle>{escape(corpus_sigle)}</korpusSigle>"
        f'<c.title type="main">{escape(title)}</c.title></titleStmt></fileDesc></idsHeader>'
    )


def doc_header(sigle: Sigle, meta: MetaData) -> str:
    admin = meta.corpus.administrative
    return (
        f'{XML_DECL}<idsHeader type="document" pattern="text" version="1.0" TEIform="teiHeader">'
        f"<fileDesc><titleStmt><dokumentSigle>{escape(sigle.corpus)}/{escape(sigle.doc)}</dokumentSigle>"
        f"<d.title>{escape(_value(admin.corpus_admin_name))}</d.title></titleStmt></fileDesc>"
        + _xeno([("string", "subcorpus", _value(meta.corpus.subcorpus.corpus_subcorpus_signet))])
        + "</idsHeader>"
    )


def l1_names(meta: MetaData) -> list[str]:
    names = []
    for lang in meta.learner.language or []:
        if any(_value(s) == "L1" for s in lang.learner_language_status or []):
            names.append(_value(lang.learner_language_iso639_3.name_de))
    return names


def text_header(sigle: Sigle, meta: MetaData, view: str = "learner", view_name: str = "") -> str:
    socio = meta.learner.sociodemographic
    prof = meta.text.proficiency
    title = _value(meta.task.task_title) or sigle.text
    fields = [
        ("string", "cefr", _value(prof.text_proficiency_cefrMin)),
        ("string", "gender", _value(socio.learner_socio_gender)),
        ("string", "age", _value(socio.learner_socio_ageProduction)),
        ("string", "taskId", _value(meta.task.task_id)),
        ("string", "textIdOrig", _value(meta.text.text_ID_orig)),
        ("string", "view", view),
        ("string", "dakodaView", view_name),
    ]
    fields += [("keyword", "L1", name) for name in l1_names(meta)]
    return (
        f'{XML_DECL}<idsHeader type="text" pattern="text" version="1.0" TEIform="teiHeader">'
        f"<fileDesc><titleStmt><textSigle>{escape(sigle.i5_text_sigle)}</textSigle>"
        f"<t.title>{escape(title)}</t.title></titleStmt>"
        f'<sourceDesc><biblStruct><analytic><h.title type="main">{escape(title)}</h.title></analytic>'
        f"</biblStruct></sourceDesc></fileDesc>"
        + _xeno(fields)
        + "</idsHeader>"
    )
