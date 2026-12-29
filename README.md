# DAKODA corpora in KorAP

This repository makes DAKODA learner corpora (UIMA XMI) searchable in [KorAP](https://korap.ids-mannheim.de/), including DAKODA's own annotations and metadata.

The pipeline has two separate parts:

1. **Conversion** (`dakoda2korap`, Python): reads a corpus with [dakoda-core](https://github.com/dakoda-project/dakoda-core) and writes KorAP-XML.
2. **Ingestion** (`Makefile`): KorAP-XML → Krill JSON ([korapxmltool](https://github.com/KorAP/korapxmltool)) → Lucene index ([Krill](https://github.com/KorAP/Krill)) → KorAP instance ([KorAP-Docker](https://github.com/KorAP/KorAP-Docker)). These are the same tools and steps as in [KorAP-Ingestion](https://github.com/KorAP/KorAP-Ingestion), minus the TEI conversion and the annotation with KorAP's own taggers.

## Requirements

- Python 3.9–3.13; 3.14 is blocked only by dakoda-core 0.2.0 (default: the newest of `python3.13` … `python3.10`, else `python3`; change with `PYTHON_FOR_VENV=...`)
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

All public DAKODA corpora (the list in dakoda-core's `DakodaPublicCorpusName`) in one index:

```bash
make krill-all                                        # downloads from dakoda.org
make krill-all DAKODA_REPO=~/Downloads/dakoda_repo    # or: local copy with open/<CORPUS>/<CORPUS>_xmi.zip
make krill-all CORPORA="MERL-L2 COGS-L2"              # only some corpora
make serve
```

## Simple search UI

KorAP's own interface (Kalamar) offers many query languages and options. For quick searches there is a minimal alternative on top of the same backend:

```bash
make ui             # http://localhost:8765
```

Pick a corpus from the dropdown (single corpora such as `MERL-L2-TH`, or all learner / all TH corpora at once) and enter a [CQP](https://cwb.sourceforge.io/files/CQP_Manual/) query, e.g. `[l="gehen" & p="VVFIN"]`. The search page also lets you write UD tags without the prefix (`[u="NOUN"]`) and adds `dakoda/` before sending the query; prefixed queries from old links are shown in the short form. Hits are shown as KWIC lines with text sigle, CEFR level and L1. The URL contains corpus, query and page, so searches can be bookmarked. The UI (`ui/index.html`, `scripts/ui.py`) needs only Python's standard library and a running KorAP (`make serve`).

**Natural-language queries.** The box above the CQP field takes a request in German or English (e.g. „Nebensätze mit weil und Verb am Ende“) and has a local language model translate it into CQP. The generated query appears in the CQP field with a short explanation, so it can be checked and edited, and is run directly. Each suggestion is test-run in KorAP first; if KorAP cannot parse it or it finds nothing, the model gets the feedback and tries again. Translation runs entirely on the local machine via [Ollama](https://ollama.com):

```bash
ollama pull qwen3:8b                 # once, about 5 GB
make ui                              # or: make ui NL_MODEL=<another Ollama model>
python3 scripts/nl2cqp.py "Perfekt mit sein"      # translate on the command line
python3 scripts/nl2cqp.py --heldout --model qwen3:8b   # compare models on test requests
```

The prompt (tagsets, syntax rules, example constructions) is in `scripts/nl2cqp.py`. On the built-in test requests, qwen3:8b gets about 10 of 12 unseen requests right in 1–2 s each, mistral (7B, 2023) about 2. Without Ollama, the rest of the UI works as before.

Known limitation of KorAP's CQP: a literal `?` cannot be searched; use `[p="$[.]"]` for sentence-final punctuation.

## Make targets and options

| Target | Result |
|---|---|
| `make convert` | per view (`learner`, `th`): `build/<name>-<view>.zip` (base) + `.dakoda.zip` + `.stage.zip` |
| `make krill` | `build/<name>-learner.krill.tar`, `build/<name>-th.krill.tar` |
| `make krill-all` | `make krill` for every corpus in `CORPORA` |
| `make index` | `target/index` from **all** `build/*.krill.tar`; a running instance is restarted |
| `make serve` / `make stop` | start/stop KorAP (Kalamar + Kustvakt) |
| `make smoke` | test queries; fails if any query returns no hits |
| `make ui` | simple search UI (corpus dropdown + CQP) at <http://localhost:8765> |
| `make test` | unit tests |
| `make clean` | stop the instance, delete `build/` and `target/` |

| Variable | Default | Meaning |
|---|---|---|
| `CORPUS` | `corpora/MERL-L2_xmi` | XMI folder, zip archive, or name of a public DAKODA corpus (then downloaded from dakoda.org) |
| `NAME` | derived from `CORPUS` (`merl-l2`) | base name of the files in `build/` |
| `CORPORA` | all public DAKODA corpora | corpus names for `krill-all` |
| `DAKODA_REPO` | – | local copy of the DAKODA repository for `krill-all` (instead of downloading) |
| `KORAP_PORT` | `64543` | KorAP port |
| `UI_PORT` | `8765` | port of the simple search UI |
| `JAVA_HOME` | – | Java 21+ for korapxmltool and Krill |

Several corpora in one index:

```bash
make krill CORPUS=corpora/MERL-L2_xmi
make krill CORPUS=/path/to/other/CORPUS_xmi
make serve
```

The converter can also be called directly: `.venv/bin/dakoda2korap <corpus> -o build [--views learner TH] [--limit N]`.

## Mapping DAKODA → KorAP

**Views as corpora:** the learner text and the target hypothesis (TH) of a DAKODA corpus become two independent KorAP corpora, `<corpus>-learner` and `<corpus>-TH`, e.g. `MERL-L2-learner` and `MERL-L2-TH`. Which CAS view is used is decided by dakoda-core (`doc.learner`, `doc.target_hypothesis`; currently `ctok` and `mixtral_th1`). Documents without that view are skipped, so a corpus without it has no TH corpus (among the public corpora: BMAT-L2).

**Sigle:** `<corpus>-<view>/<corpus>/<document>`, e.g. `MERL-L2-TH/MERL-L2/1023-0001416`. KorAP uses `_` and `.` as separators in text IDs, so `_` in document IDs is replaced by `-`; the original ID is kept in the metadata field `textIdOrig`.

**Primary text and annotations** come from the respective view; both views carry the same layers:

| Annotation | KorAP layer | Example |
|---|---|---|
| Tokens, sentences | `base` | `<base/s=s>` |
| Lemma | `dakoda/l` | `[l=gehen]` |
| STTS part of speech | `dakoda/p` | `[p=VVFIN]` |
| UD part of speech | `dakoda/u` | `[dakoda/u=VERB]` |
| UD dependencies | `dakoda/d` | `node ->dakoda/d[func="amod"] node` (ANNIS QL) |
| Topological fields | `dakoda/c` | `<c=VF>` |
| Acquisition stages | `stage/c` | `<stage/c=INV>` |

**Default foundry:** `make serve` starts Kustvakt with [lib/kustvakt-lite.conf](lib/kustvakt-lite.conf) (mounted via [lib/compose.dakoda.yaml](lib/compose.dakoda.yaml)), which makes `dakoda` the default foundry instead of KorAP's usual `tt`/`marmot`/`corenlp`. So `[l=gehen]`, `[p=VVFIN]` and `<c=VF>` need no prefix (the long form `dakoda/p` works too). UD tags (`dakoda/u`), dependencies (`dakoda/d`) and stages (`stage/c`) always need the prefix: KorAP has no default-foundry setting for the `u` layer, ignores it for relations, and `stage` is a second foundry. Without the config, unprefixed queries silently return 0 hits.

**Acquisition stages** (`stage/c`: `SVO`, `SEP`, `INV`, `VEND`) annotate the finite verb of a clause. In KorAP's CQP they work reliably only alone (`<stage/c=INV>`, `<stage/c=INV> | <stage/c=VEND>`) or followed by exactly one token, the stage verb itself (`<stage/c=VEND> [p="VMFIN"]`, `<stage/c=INV> [l="sein"]`). With tokens before the tag, or more than one after it, KorAP matches shifted positions (e.g. `[l="weil"] []{0,8} <stage/c=VEND>` highlights only *weil*); `within <stage/c=...>`, quotes and `|` inside the tag are rejected. Poliqarp's `contains(<stage/c=INV>, [dakoda/l="sein"])` gives the same hits as the CQP form.

**Metadata** (minimal set, usable in the corpus filter):

| Field | Source | Example |
|---|---|---|
| `title` | task title | `title ~ "Au Pair"` |
| `cefr` | `text_proficiency_cefrMin` | `cefr = "B1"` |
| `L1` | languages with status L1 (German names, keyword field) | `L1 ~ "Russisch"` |
| `gender`, `age` | learner sociodemographics | `gender = "female"` |
| `taskID` | task ID | `taskID = "MERL-L2_task_10"` |
| `view` | `learner` or `TH` | `view = "TH"` |
| `dakodaView` | CAS view name | `dakodaView = "mixtral_th1"` |
| `docSubcorpus`, `docTitle` | subcorpus acronym and name | `docSubcorpus = "MERL-L2"` |

Keyword fields such as `L1` are indexed in lowercase and must be queried with `~` instead of `=`.

## Limitations (v1)

- Only the TH view selected by dakoda-core is included; other TH views (`mbartgec_th1`, `transgec_th1`, `man_th*`), `ctok_lincomb` and the `spacy_*` views are not.
- Learner and TH texts are not aligned in KorAP (DAKODA's `crosslayermap` is not mapped); compare them via the shared `textIdOrig`.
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
