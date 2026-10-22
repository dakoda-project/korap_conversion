"""Command line entry point: dakoda2korap <corpus> -o <outdir>."""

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

from .convert import BASE, DAKODA, STAGE, convert_document, sigle_for
from .metadata import corpus_header, doc_header

log = logging.getLogger("dakoda2korap")

CORPUS_SIGLE = "DAKODA"

_corpus = None


def _init_worker(source: str):
    global _corpus
    _corpus = Dakoda(source)


def _convert(index: int):
    doc = _corpus[index]
    try:
        # MetaData.from_cas avoids doc.meta, which writes a cache file into the corpus folder
        meta = MetaData.from_cas(doc.cas)
        subcorpus = str(meta.corpus.subcorpus.corpus_subcorpus_signet or _corpus.name)
        sigle = sigle_for(doc, CORPUS_SIGLE, subcorpus)
        return doc.id, sigle, meta, convert_document(doc, sigle, meta), None
    except Exception as e:  # report and skip broken documents
        return doc.id, None, None, None, f"{type(e).__name__}: {e}"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("corpus", help="corpus folder, zip archive, or DAKODA corpus name")
    ap.add_argument("-o", "--outdir", default="build", type=Path)
    ap.add_argument("-n", "--name", help="output base name (default: lowercased corpus name)")
    ap.add_argument("-j", "--jobs", type=int, default=None, help="worker processes")
    ap.add_argument("--limit", type=int, help="convert only the first N documents")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    corpus = Dakoda(args.corpus)
    name = args.name or re.sub(r"_xmi$", "", corpus.name).lower()
    n = min(len(corpus), args.limit or len(corpus))
    args.outdir.mkdir(parents=True, exist_ok=True)

    zips = {f: zipfile.ZipFile(args.outdir / (f"{name}.zip" if f == BASE else f"{name}.{f}.zip"), "w", zipfile.ZIP_DEFLATED)
            for f in (BASE, DAKODA, STAGE)}
    failed, docs_written = [], set()
    try:
        with ProcessPoolExecutor(args.jobs, initializer=_init_worker, initargs=(args.corpus,)) as pool:
            for done, (doc_id, sigle, meta, entries, error) in enumerate(pool.map(_convert, range(n), chunksize=4), 1):
                if error:
                    log.warning("skipped %s: %s", doc_id, error)
                    failed.append(doc_id)
                    continue
                if not docs_written:
                    zips[BASE].writestr(f"{sigle.corpus}/header.xml", corpus_header(sigle.corpus, "DAKODA"))
                if (sigle.corpus, sigle.doc) not in docs_written:
                    zips[BASE].writestr(f"{sigle.corpus}/{sigle.doc}/header.xml", doc_header(sigle, meta))
                    docs_written.add((sigle.corpus, sigle.doc))
                for foundry, files in entries.items():
                    for path, content in files.items():
                        zips[foundry].writestr(path, content)
                if done % 100 == 0:
                    log.info("%d/%d documents", done, n)
    finally:
        for z in zips.values():
            z.close()

    log.info("converted %d of %d documents into %s/%s*.zip", n - len(failed), n, args.outdir, name)
    if failed:
        log.warning("%d documents failed: %s", len(failed), ", ".join(failed))
    return 1 if failed and len(failed) == n else 0


if __name__ == "__main__":
    sys.exit(main())
