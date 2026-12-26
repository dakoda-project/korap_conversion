"""Command line entry point: dakoda2korap <corpus> -o <outdir>.

Every view (learner text, target hypothesis) is written as a KorAP corpus of
its own: <outdir>/<name>-<view>.zip plus one <name>-<view>.<foundry>.zip per
annotation foundry.
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from dakoda import Dakoda
from dakoda.metadata import MetaData

from .convert import BASE, DAKODA, STAGE, VIEWS, cas_view_name, convert_document, sigle_for
from .metadata import corpus_header, doc_header

log = logging.getLogger("dakoda2korap")

FOUNDRIES = (BASE, DAKODA, STAGE)
VIEW_TITLES = {"learner": "learner text", "TH": "target hypothesis"}

_corpus = None
_views: list[str] = []


def _init_worker(source: str, views: list[str]):
    global _corpus, _views
    _corpus, _views = Dakoda(source), views


def _convert(index: int):
    """Convert one document; returns (doc id, meta, {view: (sigle, entries, error)})."""
    doc = _corpus[index]
    try:
        # MetaData.from_cas avoids doc.meta, which writes a cache file into the corpus folder
        meta = MetaData.from_cas(doc.cas)
        subcorpus = str(meta.corpus.subcorpus.corpus_subcorpus_signet or _corpus.name)
    except Exception as e:
        error = f"{type(e).__name__}: {e}"
        return doc.id, None, {view: (None, None, error) for view in _views}
    results = {}
    for view in _views:
        try:
            sigle = sigle_for(doc, subcorpus, view)
            results[view] = (sigle, convert_document(doc, sigle, meta, view), None)
        except Exception as e:  # report and skip broken documents
            results[view] = (None, None, f"{type(e).__name__}: {e}")
    return doc.id, meta, results


def output_name(name: str, view: str) -> str:
    return f"{name}-{view.lower()}"


class _ViewWriter:
    """Writes the zips for one view; files are created only once a document succeeds."""

    def __init__(self, outdir: Path, name: str, view: str):
        self.outdir, self.base, self.view = outdir, output_name(name, view), view
        self.zips: dict[str, zipfile.ZipFile] = {}
        self.headers_written: set[str] = set()
        self.converted, self.failed = 0, []

    def path(self, foundry: str) -> Path:
        return self.outdir / (f"{self.base}.zip" if foundry == BASE else f"{self.base}.{foundry}.zip")

    def write(self, sigle, meta, entries):
        if not self.zips:
            self.zips = {f: zipfile.ZipFile(self.path(f), "w", zipfile.ZIP_DEFLATED) for f in FOUNDRIES}
        base = self.zips[BASE]
        if sigle.corpus not in self.headers_written:
            title = f"{sigle.doc} ({VIEW_TITLES[self.view]}, {cas_view_name(self.view)})"
            base.writestr(f"{sigle.corpus}/header.xml", corpus_header(sigle.corpus, title))
            self.headers_written.add(sigle.corpus)
        doc_key = f"{sigle.corpus}/{sigle.doc}"
        if doc_key not in self.headers_written:
            base.writestr(f"{doc_key}/header.xml", doc_header(sigle, meta))
            self.headers_written.add(doc_key)
        for foundry, files in entries.items():
            for path, content in files.items():
                self.zips[foundry].writestr(path, content)
        self.converted += 1

    def close(self):
        for z in self.zips.values():
            z.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("corpus", help="corpus folder, zip archive, or DAKODA corpus name")
    ap.add_argument("-o", "--outdir", default="build", type=Path)
    ap.add_argument("-n", "--name", help="output base name (default: lowercased corpus name)")
    ap.add_argument("--views", nargs="+", choices=list(VIEWS), default=list(VIEWS),
                    help="views to convert, each into a corpus of its own (default: all)")
    ap.add_argument("-j", "--jobs", type=int, default=None, help="worker processes")
    ap.add_argument("--limit", type=int, help="convert only the first N documents")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    corpus = Dakoda(args.corpus)
    name = args.name or re.sub(r"_xmi$", "", corpus.name).lower()
    n = min(len(corpus), args.limit or len(corpus))
    args.outdir.mkdir(parents=True, exist_ok=True)

    writers = {view: _ViewWriter(args.outdir, name, view) for view in args.views}
    # remove leftovers of an earlier run, so a view that now yields nothing leaves no stale zips
    for w in writers.values():
        for f in FOUNDRIES:
            w.path(f).unlink(missing_ok=True)
    try:
        with ProcessPoolExecutor(args.jobs, initializer=_init_worker, initargs=(args.corpus, args.views)) as pool:
            for done, (doc_id, meta, results) in enumerate(pool.map(_convert, range(n), chunksize=4), 1):
                for view, (sigle, entries, error) in results.items():
                    if error:
                        log.warning("skipped %s (%s): %s", doc_id, view, error)
                        writers[view].failed.append(doc_id)
                    else:
                        writers[view].write(sigle, meta, entries)
                if done % 100 == 0:
                    log.info("%d/%d documents", done, n)
    finally:
        for w in writers.values():
            w.close()

    for view, w in writers.items():
        if w.converted:
            log.info("%s: converted %d of %d documents into %s*.zip", view, w.converted, n, args.outdir / w.base)
        else:
            log.warning("%s: no document could be converted, no output written", view)
        if w.failed and w.converted:
            log.warning("%s: %d documents failed: %s", view, len(w.failed), ", ".join(w.failed[:20]) + (" …" if len(w.failed) > 20 else ""))
    return 0 if any(w.converted for w in writers.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
