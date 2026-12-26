"""Smoke test against a running KorAP instance: every query must return hits."""

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request

QUERIES = [
    ("full text", "Herren", "poliqarp", None),
    ("lemma", "[dakoda/l=gehen]", "poliqarp", None),
    ("STTS", "[dakoda/p=VVFIN]", "poliqarp", None),
    ("UPOS", "[dakoda/u=VERB]", "poliqarp", None),
    ("UD dependency", 'node ->dakoda/d[func="amod"] node', "annis", None),
    ("topological field", "<dakoda/c=VF>", "poliqarp", None),
    ("stage", "<stage/c=INV>", "poliqarp", None),
    ("default foundry: lemma", "[l=gehen]", "poliqarp", None),
    ("default foundry: STTS", "[p=VVFIN]", "poliqarp", None),
    ("default foundry: topological field", "<c=VF>", "poliqarp", None),
    ("sentence", "<base/s=s>", "poliqarp", None),
    ("metadata: cefr", "[dakoda/u=VERB]", "poliqarp", 'cefr = "B1"'),
    ("metadata: L1", "[dakoda/u=VERB]", "poliqarp", 'L1 ~ "Russisch"'),
    ("corpus: learner", "[dakoda/u=VERB]", "poliqarp", 'corpusSigle = "MERL-L2-learner"'),
    ("corpus: TH", "[dakoda/u=VERB]", "poliqarp", 'corpusSigle = "MERL-L2-TH"'),
    ("TH: stage", "<stage/c=INV>", "poliqarp", 'corpusSigle = "MERL-L2-TH"'),
    ("TH: dependency", 'node ->dakoda/d[func="nsubj"] node', "annis", 'corpusSigle = "MERL-L2-TH"'),
    ("metadata: view", "[dakoda/u=VERB]", "poliqarp", 'view = "TH" & docSigle = "MERL-L2-TH/MERL-L2"'),
]


def search(api, q, ql, cq):
    params = {"q": q, "ql": ql, "cutoff": "false", "count": 1}
    if cq:
        params["cq"] = cq
    with urllib.request.urlopen(f"{api}?{urllib.parse.urlencode(params)}", timeout=60) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=64543)
    ap.add_argument("--wait", type=int, default=120, help="seconds to wait for the API")
    args = ap.parse_args()
    api = f"http://localhost:{args.port}/api/v1.0/search"

    deadline = time.time() + args.wait
    while True:
        try:
            search(api, "Herren", "poliqarp", None)
            break
        except Exception as e:
            if time.time() > deadline:
                print(f"KorAP API not reachable at {api}: {e}")
                return 1
            time.sleep(3)

    failed = 0
    for label, q, ql, cq in QUERIES:
        try:
            d = search(api, q, ql, cq)
            hits = d.get("meta", {}).get("totalResults", 0)
            problem = d.get("errors") or ("no hits" if not hits or hits < 1 else None)
        except Exception as e:
            hits, problem = 0, str(e)
        failed += bool(problem)
        print(f"{'FAIL' if problem else 'ok':4}  {label:20} {hits:>7}  {q}{'  | ' + cq if cq else ''}{'  -> ' + str(problem) if problem else ''}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
