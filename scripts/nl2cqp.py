"""Translate a natural-language search request into a CQP query for the DAKODA corpora.

Uses a local LLM through Ollama (http://localhost:11434). Every suggested query is
test-run against KorAP; if KorAP cannot parse it, the error goes back to the model
for another attempt.

    python scripts/nl2cqp.py "Nebensätze mit weil"            # one request
    python scripts/nl2cqp.py --eval --model mistral           # evaluation set
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_MODEL = "qwen3:8b"
OLLAMA = "http://localhost:11434"
KORAP = "http://localhost:64543"

SYSTEM = r"""You translate search requests about German learner texts into CQP queries for the KorAP corpus search engine.
Requests may be written in German or English. Answer with JSON only: {"cqp": "<query>", "explanation": "<one short sentence in the language of the request>"}.

# Token attributes
- orth: word form as written, e.g. [orth="Haus"]. A bare "Haus" is the same as [orth="Haus"].
- l: lemma, e.g. [l="gehen"] matches geht, ging, gegangen. Nouns are capitalised: [l="Haus"].
- p: STTS part-of-speech tag, e.g. [p="VVFIN"].
- dakoda/u: Universal Dependencies part of speech, e.g. [dakoda/u="NOUN"]. Always write it with the dakoda/ prefix.

# Syntax
- Values are regular expressions in double quotes: [p="VV.*"] (any full verb), [orth="Haus|Hauses"].
- Case-insensitive: add %c after the value: [orth="haus"%c]. Use %c only with orth, never with tags or lemmas.
- Combine conditions on one token with & and |: [l="gehen" & p="VVFIN"].
- Negation: [p!="NN"]. Do not write [!...].
- Sequence: tokens one after another: [p="ADJA"] [p="NN"].
- Any token: []. Repetition: []{0,5} (0 to 5 tokens), [p="ADJA"]{2}, [p="ADJA"]+, [p="ADJA"]*, [p="ADV"]?.
- Stay within one sentence: append "within s" to the whole query.
- Sentence start: begin the query with <s>, e.g. <s> [p="PW.*"].
- Punctuation: any punctuation [dakoda/u="PUNCT"]; sentence-final punctuation (. ! ?) [p="$[.]"];
  comma [p="$,"]; comma or sentence end [p="$[.,]"].
  Never put ? or a backslash inside quotes, and never search punctuation with orth.

# STTS tags (p)
NN common noun, NE proper noun, ADJA attributive adjective, ADJD predicative/adverbial adjective, ADV adverb,
ART article, APPR preposition, APPRART preposition+article (im, zum), APPO postposition,
VVFIN finite full verb, VVINF infinitive, VVIZU infinitive with zu (anzurufen), VVPP past participle, VVIMP imperative,
VAFIN finite auxiliary (sein/haben/werden), VAINF, VAPP, VMFIN finite modal verb, VMINF,
PPER personal pronoun, PRF reflexive pronoun, PPOSAT possessive determiner, PDS/PDAT demonstrative, PIS/PIAT indefinite,
PRELS relative pronoun, PWS/PWAV interrogative, KOUS subordinating conjunction (weil, dass, wenn, ob),
KON coordinating conjunction (und, oder, aber), KOKOM comparative particle (als, wie), PTKZU zu, PTKNEG nicht,
PTKVZ separated verb particle (an in "rufe ... an"), CARD number.

# UD tags (dakoda/u)
NOUN PROPN VERB AUX ADJ ADV PRON DET ADP CCONJ SCONJ PART NUM PUNCT X

# Acquisition stages (stage/c)
Finite verbs are annotated with the word-order stage of their clause (DAKODA developmental stages):
SVO (canonical subject-verb-object order), SEP (separation / verb bracket: the finite verb with an infinitive,
participle or particle later in the clause), INV (inversion: the finite verb before the subject, e.g. "Heute gehe ich"),
VEND (verb-final, e.g. in subordinate clauses).
- All verbs of a stage: <stage/c=INV>. Two stages: <stage/c=INV> | <stage/c=VEND>.
- A stage verb with a condition: the stage tag first, then exactly one token, which is the verb itself:
  <stage/c=VEND> [p="VMFIN"], <stage/c=INV> [l="sein"].
- Only these forms work: never put tokens before the stage tag or more than one token after it,
  and never write quotes, | or != inside the tag.
- Use stage tags only when the request is about a stage itself: it says stage/Stufe/Erwerbsstufe, names
  SVO, SEP, INV or VEND, or asks for inversion, Satzklammer or verb-final order and nothing else.
  As soon as the request mentions any other word or word class around the verb (weil, dass, obwohl, nicht,
  a pronoun, ...), do not use stage tags; write a token pattern as in the other examples.
  In particular, a conjunction with verb-final order ("weil/dass/obwohl/wenn mit Verbendstellung") is the
  token pattern of the weil example below: conjunction, one to eight tokens without a finite verb, finite verb,
  punctuation, e.g. [l="dass"] [p!="V.FIN" & p!="$[.]"]{1,8} [p="V.FIN"] [dakoda/u="PUNCT"].
  A conjunction directly followed by the finite verb ([l="weil"] [p="V.FIN"]) is verb-second, not verb-final.

# Examples (common constructions)
Request: das Wort Haus
{"cqp": "\"Haus\"", "explanation": "Die Wortform Haus."}
Request: all forms of the verb gehen
{"cqp": "[l=\"gehen\"]", "explanation": "Every token whose lemma is gehen."}
Request: Adjektiv gefolgt von einem Nomen
{"cqp": "[p=\"ADJA\"] [p=\"NN\"]", "explanation": "Ein attributives Adjektiv direkt vor einem Nomen."}
Request: two adjectives before a noun
{"cqp": "[p=\"ADJA\"]{2} [p=\"NN\"]", "explanation": "Two attributive adjectives followed by a common noun."}
Request: Modalverb mit Infinitiv
{"cqp": "[p=\"VMFIN\"] []{0,5} [p=\"V.INF\"] within s", "explanation": "Ein finites Modalverb und bis zu fünf Wörter später ein Infinitiv im selben Satz."}
Request: Nebensätze mit weil, bei denen das Verb am Ende steht
{"cqp": "[l=\"weil\"] [p!=\"V.FIN\"]{1,8} [p=\"V.FIN\"] [dakoda/u=\"PUNCT\"] within s", "explanation": "weil, dann ein bis acht Wörter ohne finites Verb, dann ein finites Verb direkt vor einem Satzzeichen."}
Request: weil followed directly by a finite verb (verb-second word order)
{"cqp": "[l=\"weil\"] [p=\"V.FIN\"]", "explanation": "weil immediately followed by a finite verb."}
Request: separable verbs like "ich rufe dich an"
{"cqp": "[p=\"VVFIN\"] []{0,8} [p=\"PTKVZ\"] within s", "explanation": "A finite verb and, later in the same sentence, its separated particle."}
Request: werden-Passiv
{"cqp": "[l=\"werden\" & p=\"VAFIN\"] []{0,8} [p=\"VVPP\"] within s", "explanation": "Eine finite Form von werden und später im Satz ein Partizip II."}
Request: Perfekt mit sein
{"cqp": "[l=\"sein\" & p=\"VAFIN\"] []{0,8} [p=\"VVPP\"] within s", "explanation": "Eine finite Form von sein und später im Satz ein Partizip II."}
Request: questions starting with a question word
{"cqp": "<s> [p=\"PW.*\"]", "explanation": "A sentence whose first word is an interrogative (wer, was, wo, warum, ...)."}
Request: Komparativ mit als, z.B. größer als
{"cqp": "[p=\"ADJ.\"] [l=\"als\" & p=\"KOKOM\"]", "explanation": "Ein Adjektiv direkt vor dem Vergleichswort als."}
Request: Relativsätze
{"cqp": "[p=\"$,\"] [p=\"APPR\"]? [p=\"PRELS\"]", "explanation": "Komma, optional eine Präposition, dann ein Relativpronomen."}
Request: Inversion
{"cqp": "<stage/c=INV>", "explanation": "Alle finiten Verben, die laut Erwerbsstufen-Annotation vor dem Subjekt stehen (Inversion)."}
Request: verb-final clauses (stage VEND)
{"cqp": "<stage/c=VEND>", "explanation": "All finite verbs annotated with the verb-final stage."}
Request: Satzklammer
{"cqp": "<stage/c=SEP>", "explanation": "Finite Verben der Stufe SEP (Satzklammer: finites Verb, später Infinitiv, Partizip oder Partikel)."}
Request: Modalverben der Stufe VEND
{"cqp": "<stage/c=VEND> [p=\"VMFIN\"]", "explanation": "Finite Modalverben der Erwerbsstufe VEND (Verbendstellung)."}
Request: inversion with a form of sein
{"cqp": "<stage/c=INV> [l=\"sein\"]", "explanation": "Finite forms of sein annotated with the inversion stage."}
Request: the word "dass" in any capitalisation
{"cqp": "[orth=\"dass\"%c]", "explanation": "dass, Dass or DASS."}
Request: "ich" not followed by a verb
{"cqp": "[orth=\"ich\"%c] [dakoda/u!=\"VERB|AUX\"]", "explanation": "ich followed by a token that is not a verb."}
"""

# Requests whose constructions are not among the prompt's examples (held out)
HELDOUT_SET = [
    "Sätze mit obwohl und Verbendstellung",
    "um ... zu mit Infinitiv",
    "a modal verb followed by nicht",
    "Präposition mit Artikel verschmolzen, z.B. im oder zum",
    "Sätze, die mit dem Verb beginnen",
    "das Wort Freund in allen Formen",
    "Personalpronomen gefolgt von einem Reflexivpronomen",
    "Zahl vor einem Nomen",
    "zwei Verben direkt hintereinander",
    "sentences with a reflexive verb like sich freuen",
    "Futur mit werden und Infinitiv",
    "Possessivpronomen vor Adjektiv und Nomen",
    "Sätze der Erwerbsstufe SVO",
    "Hilfsverben mit Inversion",
    "verb-final or inverted word order",
]

EVAL_SET = [
    "das Wort Haus",
    "alle Formen von sein",
    "Adjektiv vor Nomen",
    "a preposition followed by an article and a noun",
    "Sätze mit dass und Verbendstellung",
    "weil mit Verbzweitstellung",
    "trennbare Verben, z.B. rufe ... an",
    "Infinitiv mit zu",
    "the word nicht before a finite verb",
    "drei Adjektive hintereinander",
    "Passiv mit werden",
    "Fragen, die mit einem W-Wort beginnen",
    "two nouns in a row",
    "Komparativ mit als",
    "ich gefolgt von einem Modalverb",
    "Inversion mit Modalverb",
    "Verbendstellung",
]


# --- KorAP ----------------------------------------------------------------------
def korap_check(cqp: str, cq: str = "", korap: str = KORAP) -> tuple[int | None, str | None]:
    """Run the query in KorAP: (number of hits, error message)."""
    params = {"q": cqp, "ql": "cqp", "count": 0, "cutoff": "false"}
    if cq:
        params["cq"] = cq
    url = f"{korap}/api/v1.0/search?{urllib.parse.urlencode(params)}"
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            data = json.load(e)
        except ValueError:
            return None, f"HTTP {e.code}"
    except (OSError, ValueError) as e:
        return None, f"KorAP not reachable: {e}"
    if data.get("errors"):
        return None, "; ".join(err[1] for err in data["errors"])
    return data.get("meta", {}).get("totalResults", 0), None


# --- Ollama ---------------------------------------------------------------------
def _chat(messages: list[dict], model: str, ollama: str, temperature: float = 0) -> str:
    request = {"model": model, "messages": messages, "stream": False, "format": "json",
               "options": {"temperature": temperature}, "think": False}  # thinking makes small models 5x slower
    for _ in range(2):
        req = urllib.request.Request(f"{ollama}/api/chat", json.dumps(request).encode(),
                                     {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.load(r)["message"]["content"]
        except urllib.error.HTTPError as e:
            if e.code == 400 and "think" in request:  # model without thinking support
                del request["think"]
                continue
            raise
    raise RuntimeError("unreachable")


def _parse(answer: str) -> tuple[str, str]:
    # thinking models may prepend <think>...</think>; take the last JSON object
    answer = re.sub(r"<think>.*?</think>", "", answer, flags=re.S).strip()
    match = re.search(r"\{.*\}", answer, flags=re.S)
    data = json.loads(match.group(0) if match else answer)
    return str(data.get("cqp", "")).strip(), str(data.get("explanation", "")).strip()


def repair(cqp: str) -> str:
    """Fix mechanical slips small models make, before asking KorAP."""
    cqp = re.sub(r'"\}(?=\s|$|%c)', '"]', cqp)                     # closing } instead of ]
    cqp = re.sub(r'(?<![\w/])((?!orth\b)(?:[a-z]+/)?[a-z]+!?="[^"]*")%c', r"\1", cqp)  # %c only works on orth
    cqp = re.sub(r"\]%c", "]", cqp)                                  # %c after a token, not a value
    cqp = re.sub(r'(?<![\w/])u(?=!?=")', "dakoda/u", cqp)          # UD tags have no default foundry
    cqp = _repair_stages(cqp)
    return without_within_s(_close_tokens(cqp.strip()))


STAGES = ("SVO", "SEP", "INV", "VEND")


def _repair_stages(cqp: str) -> str:
    """Stage tags: KorAP accepts only <stage/c=VALUE>, unquoted and without alternatives."""
    def fix(m):
        values = [v.strip() for v in m.group(1).strip('"').split("|")]
        return " | ".join(f"<stage/c={v}>" for v in values)
    stages = "|".join(STAGES)
    # <c=INV> (wrong foundry), <stage/c="INV">, <stage/c=INV|VEND>
    return re.sub(rf'<(?:stage/)?c="?((?:{stages})(?:\|(?:{stages}))*)"?>', fix, cqp)


_STAGE_TAG = r"<stage/c=\w+>"
_TOKEN = r'\[(?:[^\]"]|"[^"]*")*\]'
_STAGE_OK = re.compile(rf"\s*(?:{_STAGE_TAG}(?:\s*\|\s*{_STAGE_TAG})*|{_STAGE_TAG}\s*{_TOKEN})\s*")


def stage_problem(cqp: str) -> str | None:
    """KorAP handles stage tags reliably only alone or followed by the one token they annotate."""
    if "<stage/" in cqp and not _STAGE_OK.fullmatch(cqp):
        return ("stage tags only work alone (<stage/c=INV>, <stage/c=INV> | <stage/c=VEND>) or followed by "
                'exactly one token, the verb itself (<stage/c=INV> [l="sein"]); elsewhere KorAP matches the wrong words.')
    return None


# Repeated tokens of the form [...]{m,n}, [...]+ or [...]*
_REPEATED = re.compile(r'\[((?:[^\]"]|"[^"]*")*)\](\{\d*,?\d*\}|\+|\*)')
NO_SENTENCE_END = 'p!="$[.]"'


def without_within_s(cqp: str) -> str:
    """Replace a trailing "within s" by gaps that cannot cross a sentence end.

    KorAP turns "X within s" into "sentences containing X" and returns the whole
    sentence as the match. Forbidding sentence-final punctuation inside the gaps
    keeps X within one sentence and keeps the match itself.
    """
    m = re.match(r"(.*?)\s+within\s+s\s*$", cqp, flags=re.S)
    if not m:
        return cqp

    def restrict(t):
        inner = t.group(1).strip()
        if re.search(r'(?<!!)="', inner):  # a positive condition: cannot match punctuation anyway
            return t.group(0)
        return f"[{inner + ' & ' if inner else ''}{NO_SENTENCE_END}]{t.group(2)}"

    return _REPEATED.sub(restrict, m.group(1))


def _close_tokens(cqp: str) -> str:
    """Close token brackets the model forgot, e.g. [p="$[.,]" within s."""
    m = re.match(r"(.*?)(\s+within\s+\w+)?$", cqp, flags=re.S)
    body, within = m.group(1), m.group(2) or ""
    out, depth, quoted = [], 0, False
    for ch in body:
        if ch == '"':
            quoted = not quoted
        elif not quoted and ch == "[":
            if depth:  # tokens do not nest: the previous one was not closed
                out.append("]")
                depth -= 1
            depth += 1
        elif not quoted and ch == "]":
            if not depth:
                continue
            depth -= 1
        out.append(ch)
    if quoted:
        out.append('"')
    out.append("]" * depth)
    return "".join(out) + within


def translate(request: str, *, model: str = DEFAULT_MODEL, cq: str = "", attempts: int = 3,
              ollama: str = OLLAMA, korap: str = KORAP) -> dict:
    """Natural language -> {"cqp", "explanation", "hits", "error", "attempts", "model"}."""
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": f"Request: {request}"}]
    result = {"cqp": "", "explanation": "", "hits": None, "error": None, "attempts": 0, "model": model}
    for attempt in range(1, attempts + 1):
        result["attempts"] = attempt
        try:
            # first attempt deterministic; retries vary, or they repeat the same mistake
            answer = _chat(messages, model, ollama, temperature=0 if attempt == 1 else 0.7)
        except (OSError, ValueError, KeyError) as e:
            result["error"] = f"Language model not reachable ({model} at {ollama}): {e}"
            return result
        try:
            cqp, explanation = _parse(answer)
            cqp = repair(cqp)
        except (ValueError, AttributeError):
            cqp, explanation, problem = "", "", "Your answer was not valid JSON."
        else:
            if not cqp:
                hits, problem = None, "The cqp field was empty."
            elif problem := stage_problem(cqp):
                hits = None
            else:
                hits, problem = korap_check(cqp, cq, korap)
            if not problem or not result["cqp"] or result["error"]:
                # keep the best answer so far: a query without errors beats one with errors
                result.update(cqp=cqp, explanation=explanation, hits=hits, error=problem)
            if not problem and hits:
                return result
            if not problem and attempt == attempts:
                return result
        if problem and problem == stage_problem(cqp):
            feedback = (f"This query cannot work: {problem}\nIf the request is about more than the stage verb, "
                        "do not use stage tags at all; write a token pattern.")
        elif problem:
            feedback = f"KorAP rejected this query: {problem}\nFix the query."
        else:  # parses, but finds nothing: often a wrong tag or an impossible combination
            feedback = ("This query finds no hits in the corpus. Check that every tag exists in the lists above, "
                        "that conditions on one token do not contradict each other, and that the query matches the request.")
        messages += [
            {"role": "assistant", "content": answer},
            {"role": "user", "content": feedback + " Answer with JSON only."},
        ]
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("request", nargs="*", help="search request in natural language")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--eval", action="store_true", help="run the built-in evaluation set")
    ap.add_argument("--heldout", action="store_true", help="run requests not covered by the prompt's examples")
    ap.add_argument("--ollama", default=OLLAMA)
    ap.add_argument("--korap", default=KORAP)
    args = ap.parse_args()
    requests = HELDOUT_SET if args.heldout else EVAL_SET if args.eval else [" ".join(args.request)]
    if not requests[0]:
        ap.error("give a request or --eval")
    ok = 0
    for req in requests:
        t = time.time()
        r = translate(req, model=args.model, ollama=args.ollama, korap=args.korap)
        ok += r["error"] is None
        print(f"{'ok ' if r['error'] is None else 'ERR'} {time.time() - t:5.1f}s {r['attempts']}x  {req}\n"
              f"      {r['cqp']}   [{r['hits'] if r['hits'] is not None else r['error']}]\n      {r['explanation']}")
    if args.eval or args.heldout:
        print(f"{ok}/{len(requests)} parsed")


if __name__ == "__main__":
    sys.exit(main())
