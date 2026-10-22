import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest
from cassis import Cas
from dakoda import Dakoda, DakodaDocument
from dakoda.uima import load_dakoda_typesystem

from dakoda2korap import convert as c
from dakoda2korap import korapxml as kx
from dakoda2korap.cli import main
from dakoda2korap.metadata import text_header

TS = load_dakoda_typesystem()
K = "{http://ids-mannheim.de/ns/KorAP}"
CORPUS_DIR = Path(__file__).parent.parent / "corpora" / "MERL-L2_xmi"

TEXT = "Wie geht es?"
# (begin, end, lemma, STTS, UPOS, head index or None for root, deprel)
TOKENS = [
    (0, 3, "wie", "PWAV", "ADV", 1, "advmod"),
    (4, 8, "gehen", "VVFIN", "VERB", None, "root"),
    (9, 11, "es", "PPER", "PRON", 1, "nsubj"),
    (11, 12, "?", "$.", "PUNCT", 1, "punct"),
]


def make_doc() -> DakodaDocument:
    cas = Cas(typesystem=TS)
    view = cas.create_view(c.LEARNER_VIEW)
    view.sofa_string = TEXT
    T = TS.get_type
    tokens = []
    for b, e, lemma, pos, upos, _, _ in TOKENS:
        tok = T(c.T_TOKEN)(begin=b, end=e)
        tokens.append(tok)
        view.add(tok)
        view.add(T(c.T_LEMMA)(begin=b, end=e, value=lemma))
        view.add(T(c.T_POS)(begin=b, end=e, PosValue=pos))
        view.add(T(c.T_UPOS)(begin=b, end=e, PosValue=upos))
    for tok, (b, e, _, _, _, head, rel) in zip(tokens, TOKENS):
        gov = tok if head is None else tokens[head]
        view.add(T(c.T_UDEP)(begin=b, end=e, Governor=gov, Dependent=tok, DependencyType=rel, flavor="basic"))
    view.add(T(c.T_SENT)(begin=0, end=len(TEXT)))
    view.add(T(c.T_TOPO)(begin=0, end=3, FieldValue="VF"))
    view.add(T(c.T_TOPO)(begin=11, end=12, FieldValue="null"))
    view.add(T(c.T_STAGE)(begin=4, end=8, name="INV"))
    return DakodaDocument(cas, id="1023_0001416")


def make_meta(l1=("Russisch",)):
    lang = lambda name, status: SimpleNamespace(
        learner_language_status=[status], learner_language_iso639_3=SimpleNamespace(name_de=name)
    )
    return SimpleNamespace(
        task=SimpleNamespace(task_title="Brief", task_id="T1"),
        text=SimpleNamespace(text_ID_orig="1023_0001416", proficiency=SimpleNamespace(text_proficiency_cefrMin="B1")),
        learner=SimpleNamespace(
            sociodemographic=SimpleNamespace(learner_socio_gender="female", learner_socio_ageProduction="notAvailable"),
            language=[lang(n, "L1") for n in l1] + [lang("Deutsch", "L2")],
        ),
    )


def spans(xml: str):
    return ET.fromstring(xml).find(f"{K}spanList").findall(f"{K}span")


@pytest.fixture
def converted():
    doc = make_doc()
    sigle = c.sigle_for(doc, "DAKODA", "MERL-L2")
    return sigle, c.convert_document(doc, sigle, make_meta())


def test_sigle():
    sigle = c.sigle_for(make_doc(), "DAKODA", "MERL-L2")
    assert sigle.path == "DAKODA/MERL-L2/1023-0001416"
    assert sigle.docid == "DAKODA_MERL-L2.1023-0001416"
    assert sigle.i5_text_sigle == "DAKODA/MERL-L2.1023-0001416"
    with pytest.raises(ValueError):
        kx.Sigle("DAKODA", "MERL_L2", "x")


def test_base_layers(converted):
    sigle, result = converted
    base = result[c.BASE]
    p = sigle.path
    assert ET.fromstring(base[f"{p}/data.xml"]).find(f"{K}text").text == TEXT
    assert ET.fromstring(base[f"{p}/data.xml"]).get("docid") == sigle.docid
    assert [(s.get("from"), s.get("to")) for s in spans(base[f"{p}/base/tokens.xml"])] == [
        (str(b), str(e)) for b, e, *_ in TOKENS
    ]
    assert "<f name=\"name\">s</f>" in base[f"{p}/struct/structure.xml"]


def test_morpho_and_dependency(converted):
    sigle, result = converted
    files = result[c.DAKODA]
    morpho = files[f"{sigle.path}/dakoda/morpho.xml"]
    for _, _, lemma, pos, upos, _, _ in TOKENS:
        assert f'<f name="lemma">{lemma}</f><f name="pos">{pos}</f><f name="upos">{upos}</f>' in morpho
    deps = spans(files[f"{sigle.path}/dakoda/dependency.xml"])
    by_from = {s.get("from"): s.find(f"{K}rel") for s in deps}
    assert by_from["0"].get("label") == "advmod"
    assert by_from["0"].find(f"{K}span").get("from") == "4"
    # root points to the enclosing sentence
    assert by_from["4"].get("label") == "root"
    assert by_from["4"].find(f"{K}span").get("to") == str(len(TEXT))


def test_span_layers(converted):
    sigle, result = converted
    topo = result[c.DAKODA][f"{sigle.path}/dakoda/constituency.xml"]
    assert ">VF<" in topo and ">null<" not in topo
    assert ">INV<" in result[c.STAGE][f"{sigle.path}/stage/constituency.xml"]


def test_text_header():
    sigle = c.sigle_for(make_doc(), "DAKODA", "MERL-L2")
    header = ET.fromstring(text_header(sigle, make_meta(l1=("Russisch", "Polnisch"))))
    assert header.find(".//textSigle").text == "DAKODA/MERL-L2.1023-0001416"
    metas = {(m.get("name"), m.text) for m in header.iter("meta")}
    assert {("cefr", "B1"), ("gender", "female"), ("L1", "Russisch"), ("L1", "Polnisch")} <= metas
    assert not any(name == "age" for name, _ in metas)  # notAvailable is dropped


def test_missing_tokens_raises():
    cas = Cas(typesystem=TS)
    cas.create_view(c.LEARNER_VIEW).sofa_string = "x"
    doc = DakodaDocument(cas, id="a")
    with pytest.raises(c.ConversionError):
        c.convert_document(doc, kx.Sigle("A", "B", "a"), make_meta())


@pytest.mark.skipif(not CORPUS_DIR.is_dir(), reason="MERL-L2 corpus not available")
def test_real_corpus(tmp_path):
    assert main([str(CORPUS_DIR), "-o", str(tmp_path), "--limit", "3", "-j", "1"]) == 0
    assert {p.name for p in tmp_path.iterdir()} == {"merl-l2.zip", "merl-l2.dakoda.zip", "merl-l2.stage.zip"}
    assert not list(CORPUS_DIR.glob("*.json")), "conversion must not write into the corpus folder"
