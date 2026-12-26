"""Convert one view of a DAKODA document into KorAP-XML zip entries.

Each view (learner text, target hypothesis) becomes a KorAP corpus of its own,
e.g. ``MERL-L2-learner`` and ``MERL-L2-TH``. The CAS view behind each label is
the one dakoda-core returns for ``doc.learner`` / ``doc.target_hypothesis``.
"""

from __future__ import annotations

from collections import defaultdict

from dakoda import DakodaDocument
from dakoda.metadata import MetaData
from dakoda.uima import view_to_name

from . import korapxml as kx
from .metadata import text_header

# KorAP corpus suffix -> dakoda-core view key (see dakoda.uima.view_to_name)
VIEWS = {"learner": "learner", "TH": "target_hypothesis"}
LEARNER_VIEW = view_to_name["learner"]
TH_VIEW = view_to_name["target_hypothesis"]

T_TOKEN = "de.tudarmstadt.ukp.dkpro.core.api.segmentation.type.Token"
T_SENT = "de.tudarmstadt.ukp.dkpro.core.api.segmentation.type.Sentence"
T_LEMMA = "de.tudarmstadt.ukp.dkpro.core.api.segmentation.type.Lemma"
T_POS = "de.tudarmstadt.ukp.dkpro.core.api.lexmorph.type.pos.POS"
T_UPOS = "custom.UniversalDependencies.POS"
T_UDEP = "org.dakoda.syntax.UDependency"
T_TOPO = "custom.syntaxdot.topofield"
T_STAGE = "org.dakoda.Stage"

# Foundry names; korapxmltool takes the foundry from the zip file name (<corpus>.<foundry>.zip).
BASE = "base"
DAKODA = "dakoda"
STAGE = "stage"


class ConversionError(Exception):
    pass


def _select(view, type_name):
    # select() also returns subtypes; we only want the exact type
    return [a for a in view.select(type_name) if a.type.name == type_name]


def _by_span(annotations, feature) -> dict[tuple[int, int], str]:
    values = defaultdict(list)
    for a in annotations:
        values[(a.begin, a.end)].append(a.get(feature))
    return {span: "|".join(v for v in vs if v) for span, vs in values.items()}


def corpus_sigle(subcorpus: str, view: str) -> str:
    """KorAP corpus sigle for one view of a DAKODA corpus, e.g. MERL-L2-TH."""
    return f"{kx.sigle_part(subcorpus)}-{view}"


def sigle_for(doc: DakodaDocument, subcorpus: str, view: str) -> kx.Sigle:
    return kx.Sigle(corpus_sigle(subcorpus, view), kx.sigle_part(subcorpus), kx.sigle_part(doc.id))


def cas_view_name(view: str) -> str:
    """CAS view name behind a view label, as configured in dakoda-core."""
    return view_to_name[VIEWS[view]]


def convert_document(doc: DakodaDocument, sigle: kx.Sigle, meta: MetaData, view: str = "learner") -> dict[str, dict[str, str]]:
    """Return {foundry: {zip entry path: content}} for one view of one document."""
    view_name = cas_view_name(view)
    try:
        cas_view = doc.cas.get_view(view_name)
    except KeyError:
        raise ConversionError(f"no view {view_name!r}") from None
    text = cas_view.sofa_string or ""
    docid = sigle.docid

    tokens = sorted(_select(cas_view, T_TOKEN), key=lambda t: (t.begin, t.end))
    if not tokens:
        raise ConversionError(f"no tokens in view {view_name!r}")
    for t in tokens:
        if not (0 <= t.begin < t.end <= len(text)):
            raise ConversionError(f"invalid token offsets {t.begin}:{t.end}")

    sentences = sorted((s.begin, s.end) for s in _select(cas_view, T_SENT) if 0 <= s.begin < s.end <= len(text))
    if not sentences:
        sentences = [(0, len(text))]

    struct = [(0, len(text), "text", 1), (0, len(text), "body", 2)]
    struct += [(b, e, "s", 3) for b, e in sentences]

    lemmas = _by_span(_select(cas_view, T_LEMMA), "value")
    pos = _by_span(_select(cas_view, T_POS), "PosValue")
    upos = _by_span(_select(cas_view, T_UPOS), "PosValue")
    morpho = [
        kx.morpho_span(i, t.begin, t.end, {
            "lemma": lemmas.get((t.begin, t.end), ""),
            "pos": pos.get((t.begin, t.end), ""),
            "upos": upos.get((t.begin, t.end), ""),
        })
        for i, t in enumerate(tokens)
    ]

    dependency = []
    for i, d in enumerate(a for a in _select(cas_view, T_UDEP) if a.get("flavor") == "basic"):
        dep, gov, label = d.Dependent, d.Governor, d.DependencyType
        if label == "root":
            # root relations point to the enclosing sentence
            head = next(((b, e) for b, e in sentences if b <= dep.begin and dep.end <= e), (0, len(text)))
        else:
            head = (gov.begin, gov.end)
        dependency.append(kx.dependency_span(i, dep.begin, dep.end, label, *head))

    topo = [
        kx.constituency_span(i, a.begin, a.end, a.FieldValue)
        for i, a in enumerate(_select(cas_view, T_TOPO))
        if a.FieldValue and a.FieldValue != "null"
    ]
    stages = [
        kx.constituency_span(i, a.begin, a.end, a.name)
        for i, a in enumerate(_select(cas_view, T_STAGE))
        if a.name and a.end > a.begin
    ]

    p = sigle.path
    result = {
        BASE: {
            f"{p}/header.xml": text_header(sigle, meta, view, view_name),
            f"{p}/data.xml": kx.raw_text(docid, text),
            f"{p}/base/tokens.xml": kx.layer(docid, [kx.token_span(i, t.begin, t.end) for i, t in enumerate(tokens)]),
            f"{p}/struct/structure.xml": kx.layer(docid, [kx.struct_span(i, *s) for i, s in enumerate(struct)]),
        },
        DAKODA: {
            f"{p}/{DAKODA}/morpho.xml": kx.layer(docid, morpho),
            f"{p}/{DAKODA}/dependency.xml": kx.layer(docid, dependency),
            f"{p}/{DAKODA}/constituency.xml": kx.layer(docid, topo),
        },
        STAGE: {
            f"{p}/{STAGE}/constituency.xml": kx.layer(docid, stages),
        },
    }
    return result
