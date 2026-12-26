"""Simple search UI for the DAKODA corpora in a running KorAP instance.

Serves ui/index.html, a list of the indexed corpora (/corpora.json, read from the
corpus headers in the build directory plus KorAP's statistics), translates natural
language into CQP with a local LLM (/translate?text=..., see nl2cqp.py), and
forwards /api/... to KorAP, so the page talks to a single origin.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from xml.etree import ElementTree as ET

import nl2cqp

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "ui" / "index.html"
# <corpus>-learner / <corpus>-TH, see dakoda2korap.convert.corpus_sigle
VIEW_RE = re.compile(r"^(?P<corpus>.+)-(?P<view>learner|TH)$")


def corpus_headers(build_dir: Path) -> list[dict]:
    """Corpus sigles and titles from the base zips (<name>-<view>.zip) in the build directory."""
    corpora = {}
    for path in sorted(build_dir.glob("*.zip")):
        if "." in path.stem:  # foundry zips: <name>-<view>.<foundry>.zip
            continue
        with zipfile.ZipFile(path) as z:
            for entry in z.namelist():
                if entry.count("/") == 1 and entry.endswith("/header.xml"):
                    header = ET.fromstring(z.read(entry))
                    sigle = header.findtext(".//korpusSigle") or entry.split("/")[0]
                    m = VIEW_RE.match(sigle)
                    corpora[sigle] = {
                        "sigle": sigle,
                        "corpus": m["corpus"] if m else sigle,
                        "view": m["view"] if m else "",
                        "title": header.findtext(".//c.title") or sigle,
                    }
    return sorted(corpora.values(), key=lambda c: (c["corpus"].lower(), c["view"]))


class Handler(BaseHTTPRequestHandler):
    korap: str = ""
    ollama: str = nl2cqp.OLLAMA
    model: str = nl2cqp.DEFAULT_MODEL
    build_dir: Path = Path("build")
    _corpora: list[dict] | None = None

    def log_message(self, fmt, *args):  # quieter than the default access log
        if not self.path.startswith("/api/"):
            super().log_message(fmt, *args)

    def send(self, status: int, body: bytes, content_type: str):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if path in ("/", "/index.html"):
            page = PAGE.read_bytes().replace(b"__KORAP_URL__", html.escape(self.korap).encode())
            self.send(200, page, "text/html; charset=utf-8")
        elif path == "/corpora.json":
            self.send(200, json.dumps(self.corpora()).encode(), "application/json")
        elif path == "/translate":
            self.translate()
        elif path.startswith("/api/"):
            self.forward()
        else:
            self.send(404, b"not found", "text/plain")

    def translate(self):
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        text = (query.get("text") or [""])[0].strip()[:500]
        if not text:
            result = {"error": "Nothing to translate."}
        else:
            result = nl2cqp.translate(text, model=self.model, ollama=self.ollama, korap=self.korap)
            self.log_message("translate %r -> %r (%s)", text, result["cqp"], result["error"] or result["hits"])
        self.send(200, json.dumps(result).encode(), "application/json")

    def forward(self):
        try:
            with urllib.request.urlopen(self.korap + self.path, timeout=120) as r:
                self.send(r.status, r.read(), r.headers.get("Content-Type", "application/json"))
        except urllib.error.HTTPError as e:  # KorAP reports query errors as 400 with a JSON body
            self.send(e.code, e.read(), e.headers.get("Content-Type", "application/json"))
        except OSError as e:
            body = json.dumps({"errors": [[0, f"KorAP not reachable at {self.korap}: {e}"]]})
            self.send(502, body.encode(), "application/json")

    @classmethod
    def corpora(cls) -> list[dict]:
        if cls._corpora is None:
            corpora = corpus_headers(cls.build_dir)

            def stats(c):
                cq = urllib.parse.quote(f'corpusSigle="{c["sigle"]}"')
                c.update(documents=None, tokens=None)
                for _ in range(3):  # retry transient failures
                    try:
                        with urllib.request.urlopen(f"{cls.korap}/api/v1.0/statistics?cq={cq}", timeout=30) as r:
                            data = json.load(r)
                        c.update(documents=data.get("documents"), tokens=data.get("tokens"))
                        break
                    except (OSError, ValueError):
                        continue
                return c

            with ThreadPoolExecutor(4) as pool:
                corpora = list(pool.map(stats, corpora))
            if all(c["documents"] is not None for c in corpora):
                # KorAP answered for every corpus: list only those in the index, and cache
                corpora = [c for c in corpora if c["documents"]]
                cls._corpora = corpora
            return corpora
        return cls._corpora


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--korap", default="http://localhost:64543", help="KorAP base URL")
    ap.add_argument("--build-dir", type=Path, default=ROOT / "build")
    ap.add_argument("--model", default=nl2cqp.DEFAULT_MODEL, help="Ollama model for natural-language queries")
    ap.add_argument("--ollama", default=nl2cqp.OLLAMA, help="Ollama base URL")
    args = ap.parse_args()
    Handler.korap = args.korap.rstrip("/")
    Handler.model, Handler.ollama = args.model, args.ollama.rstrip("/")
    Handler.build_dir = args.build_dir
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"DAKODA search: http://localhost:{args.port}  (KorAP: {Handler.korap}, model: {args.model})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
