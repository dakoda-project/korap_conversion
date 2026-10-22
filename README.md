# DAKODA corpora in KorAP

This repository makes DAKODA learner corpora (UIMA XMI) searchable in [KorAP](https://korap.ids-mannheim.de/), including DAKODA's own annotations and metadata.

The pipeline has two separate parts:

1. **Conversion** (`dakoda2korap`, Python): reads a corpus with [dakoda-core](https://github.com/dakoda-project/dakoda-core) and writes KorAP-XML.
2. **Ingestion** (`Makefile`): KorAP-XML → Krill JSON ([korapxmltool](https://github.com/KorAP/korapxmltool)) → Lucene index ([Krill](https://github.com/KorAP/Krill)) → KorAP instance ([KorAP-Docker](https://github.com/KorAP/KorAP-Docker)). These are the same tools and steps as in [KorAP-Ingestion](https://github.com/KorAP/KorAP-Ingestion), minus the TEI conversion and the annotation with KorAP's own taggers.

## Requirements

- Python 3.9–3.13 (default: `python3.12`, change with `PYTHON_FOR_VENV=...`)
- Java 21 or newer (for korapxmltool; set `JAVA_HOME=...` if needed)
- Docker with Compose (Docker Desktop, OrbStack, …)
- `make`, `curl`, `git`

On Windows, everything works in WSL2 (Ubuntu) with Docker Desktop.

## Quick start

Put a corpus into `corpora/` (the folder is not part of the repository), e.g. `corpora/MERL-L2_xmi/*.xmi`. Then:

```bash
make setup          # venv with dakoda2korap, download korapxmltool and Krill-Indexer
make serve          # convert, index, start KorAP
make smoke          # test queries against the running instance
```

KorAP then runs at <http://localhost:64543>, the API at <http://localhost:64543/api/v1.0/search?q=Herren&ql=poliqarp>.

If the default Java is too old, e.g. with Homebrew:

```bash
make serve JAVA_HOME=/opt/homebrew/opt/openjdk@23
```

## Make targets and options

| Target | Result |
|---|---|
| `make convert` | `build/<name>.zip` (base) + `build/<name>.dakoda.zip` + `build/<name>.stage.zip` |
| `make krill` | `build/<name>.krill.tar` |
| `make index` | `target/index` from **all** `build/*.krill.tar`; a running instance is restarted |
| `make serve` / `make stop` | start/stop KorAP (Kalamar + Kustvakt) |
| `make smoke` | test queries; fails if any query returns no hits |
| `make test` | unit tests |
| `make clean` | stop the instance, delete `build/` and `target/` |

| Variable | Default | Meaning |
|---|---|---|
| `CORPUS` | `corpora/MERL-L2_xmi` | XMI folder, zip archive, or name of a public DAKODA corpus (then downloaded from dakoda.org) |
| `NAME` | derived from `CORPUS` (`merl-l2`) | base name of the files in `build/` |
| `KORAP_PORT` | `64543` | KorAP port |
| `JAVA_HOME` | – | Java 21+ for korapxmltool and Krill |

Several corpora in one index:

```bash
make krill CORPUS=corpora/MERL-L2_xmi
make krill CORPUS=/path/to/other/CORPUS_xmi
make serve
```

The converter can also be called directly: `.venv/bin/dakoda2korap <corpus> -o build [--limit N]`.

## Mapping DAKODA → KorAP

**Sigle:** `DAKODA/<subcorpus>/<document>`, e.g. `DAKODA/MERL-L2/1023-0001416`. KorAP uses `_` and `.` as separators in text IDs, so `_` in document IDs is replaced by `-`; the original ID is kept in the metadata field `textIdOrig`.

**Primary text and annotations** come from the learner view (`ctok`):

| Annotation | KorAP layer | Example |
|---|---|---|
| Tokens, sentences | `base` | `<base/s=s>` |
| Lemma | `dakoda/l` | `[dakoda/l=gehen]` |
| STTS part of speech | `dakoda/p` | `[dakoda/p=VVFIN]` |
| UD part of speech | `dakoda/u` | `[dakoda/u=VERB]` |
| UD dependencies | `dakoda/d` | `node ->dakoda/d[func="amod"] node` (ANNIS QL) |
| Topological fields | `dakoda/c` | `<dakoda/c=VF>` |
| Acquisition stages | `stage/c` | `<stage/c=INV>` |

**Metadata** (minimal set, usable in the corpus filter):

| Field | Source | Example |
|---|---|---|
| `title` | task title | `title ~ "Au Pair"` |
| `cefr` | `text_proficiency_cefrMin` | `cefr = "B1"` |
| `L1` | languages with status L1 (German names, keyword field) | `L1 ~ "Russisch"` |
| `gender`, `age` | learner sociodemographics | `gender = "female"` |
| `taskID` | task ID | `taskID = "MERL-L2_task_10"` |
| `docSubcorpus`, `docTitle` | subcorpus acronym and name | `docSubcorpus = "MERL-L2"` |

Keyword fields such as `L1` are indexed in lowercase and must be queried with `~` instead of `=`.

## Limitations (v1)

- Target hypothesis views (`*_th1`) and the `spacy_*` views are not included.
- Only a small part of the DAKODA metadata is mapped.
- `availability` is not set (KorAP: `unknown`). Fine for a local instance; a public instance needs a licence mapping per corpus.

## Project structure

```
dakoda2korap/     conversion DAKODA XMI → KorAP-XML
  convert.py      annotation layers from the learner view
  metadata.py     headers (corpus, subcorpus, text) with metadata
  korapxml.py     KorAP-XML serialization, sigles
  cli.py          command line, parallel processing
scripts/smoke.py  test queries against a running instance
tests/            unit tests (synthetic document; real corpus if available)
Makefile          ingestion pipeline
```
