# Lipi

> **Part of the [Aparsoft](https://aparsoft.com) open-source EdTech toolchain**
> Built for the [Apar Academy](https://aparacademy.com) Hindi PDF content ingestion pipeline - open-sourced for the Indian EdTech community.

[![PyPI](https://img.shields.io/pypi/v/lipi-aparsoft)](https://pypi.org/project/lipi-aparsoft/)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Tests](https://img.shields.io/badge/tests-721%20passing-brightgreen)](https://github.com/aparsoft/lipi)

---

## Decode legacy Hindi PDFs and clean noisy extracted text. KrutiDev, Chanakya, scrambled Devanagari → Unicode.

## What this does

1. **Split PDFs by page range** - extract chapters, lectures, or units out of a large PDF into separate files, with optional batch processing via a JSON config.

2. **Extract and normalize Hindi PDF text** - detect KrutiDev / Chanakya encoded PDFs, handle `scrambled_devanagari` Unicode extraction artefacts, and produce cleaner Unicode Devanagari that is searchable, copy-pasteable, and usable in NLP pipelines.

3. **Repair words that the PDF returns damaged** - many modern Unicode PDFs give parts of a word twice (`स्वावामी` for `स्वामी`). Lipi checks every word against a list of 123,000 Hindi words: a word on the list is never changed, and any other word is changed only when exactly one repair gives a word on the list.

4. **Clean already-extracted raw text** - if the PDF is gone and you only have noisy text in a database / JSON / CSV dump, reuse the same cleanup stack directly on that text.

5. **Use a smarter web extractor UI** - the Flask app shows raw-vs-cleaned comparison for Hindi extraction when it is meaningful, but keeps English / Latin chunks in a neutral single extracted-text view.

### Common use cases

- **Educational textbook ingestion**: split books chapter-wise, extract text, and normalize Hindi into searchable Unicode.
- **Already-extracted corpus cleanup**: repair noisy Hindi text already stored in a database, JSONL file, spreadsheet export, or search index without reopening the PDFs.
- **RAG / search preprocessing**: clean chapter text before chunking for embeddings, keyword search, question answering, or summarization.
- **Corpus QA and triage**: flag `scrambled_devanagari` pages, count extraction artefacts, and route only the worst pages for human review or a later LLM pass.
- **Migration of legacy content archives**: batch-convert old KrutiDev / Chanakya learning materials into Unicode Devanagari before re-publishing or analytics.

### Why this exists

Old legacy Hindi textbooks, state board materials, government circulars, and Hindi newspapers were typeset in **glyph-substitution fonts** like KrutiDev and Chanakya *before* Unicode became the standard.  These PDFs *look* correct in a viewer but the underlying bytes are ASCII - not Devanagari.  When you extract text with any standard library (`pypdf`, `pdfplumber`, `pdfminer`) you get gibberish like `osQ kjk Fk Hk`.

This toolkit detects that situation and applies a character-level reverse-mapping to give you usable Hindi text.

---

## Known Limitations

| Limitation | Detail |
|---|---|
| **Conversion is ~85-92% accurate** | KrutiDev glyph mapping is context-free. Some characters (e.g. `k`) can be the `ा` matra *or* part of a consonant cluster. Perfect accuracy requires a context-aware parser or an LLM correction pass. |
| **PDF fonts are NOT re-encoded** | `split_pdf()` copies pages byte-for-byte. The output PDFs will still render correctly in viewers, but the underlying bytes remain in the legacy encoding. Use `extract_unicode_text()` when you need the text, not the file. |
| **Chanakya support is partial** | The Chanakya mapping covers the most common characters. Documents using uncommon ligatures or regional variants may need manual review. |
| **A repair needs the right word in the list** | A name or rare word that is not in the list stays damaged and is reported in `correction_stats["unresolved"]`, with a `suggestion` when the repeat is certain. Add your own words with `lexicon_path`. |
| **A few repairs are wrong** | When the right word is missing from the list and another word is one repair away, that word is chosen (`नववाबों` becomes `नवाबों`; the page has `नव्वाबों`). `correction_stats["corrections"]` shows a sample of the changes. |
| **Some damage is not repaired** | When the PDF reader loses a letter (`क�ा` for `कक्षा`), or a word is not in the word list, the damage stays and is reported. A repeated piece that is also a word stays too: `मन न में`, `व्यवस्था था`. |
| **Some words need a whole page** | `िलए` and `चचार्` show their damage. `किवता` for `कविता` and `शीषर्क` for `शीर्षक` do not. Such a word is changed only when most words with that sign in the same text are damaged, so clean whole pages, not single words. The same holds for a repeated letter in a rare word (`निककुंज` for `निकुंज`). |
| **English inside legacy-font text is a guess** | KrutiDev stores Hindi as Latin letters, so `us` is both English and `ने`. Links and e-mail addresses are always kept. English words are kept when they are common or stand next to other English words, so a rare English word alone in a Hindi line can still be converted. |
| **Aggressive correction is heuristic** | Its fuzzy pass works only on words that are still damaged, but check the output on important documents. |

---

## Installation

```bash
# Core (PDF splitting + text extraction)
pip install lipi-aparsoft

# Unicode Hindi PDFs, when pdftotext (poppler-utils) is not on the machine
pip install "lipi-aparsoft[pdfium]"

# Optional: SymSpell-backed corrector for very large corpora
pip install "lipi-aparsoft[symspell]"

# Optional: KenLM character LM tiebreaker (auto-downloads model on first use)
pip install "lipi-aparsoft[lm]"

# Optional: ML fallback (transformers + torch, ~500 MB)
pip install "lipi-aparsoft[ml]"

# With Flask web UI
pip install "lipi-aparsoft[flask]"

# Development
pip install "lipi-aparsoft[dev]"
```

Or clone and install in editable mode:

```bash
git clone https://github.com/aparsoft/lipi.git
cd lipi
pip install -e ".[dev]"
```

### Reading Unicode Hindi PDFs

pypdf garbles PDFs whose text is already Unicode Devanagari (`सटललकू जी` for `टिल्लू जी`), so Lipi reads those pages with another program:

1. `pdftotext`, if the machine has it: `sudo apt install poppler-utils` or `brew install poppler`. It is a separate GPL program that Lipi runs and does not ship.
2. `pypdfium2` (Apache-2.0 / BSD-3-Clause), from the `pdfium` extra above.

`pdftotext` gave better text in our tests. With neither installed, `extract_unicode_text()` returns an `error` that says what to install. Legacy-font and English PDFs need neither.

> **Note:** The PyPI distribution name is `lipi-aparsoft`, but the Python import name remains `lipi`:
> ```python
> from lipi import HindiPreprocessor  # import name is always 'lipi'
> ```

---

## Quick Start

### Extract Unicode text from a Hindi PDF

```python
from lipi import HindiPreprocessor

# Convert raw KrutiDev text
unicode_text = HindiPreprocessor.convert("osQ kjk Fk", font_type="krutidev")
print(unicode_text)  # के ारा थ

# Auto-detect and convert
result = HindiPreprocessor.correct_hindi_text("eSaus gSjku gksdj ns[kk")
```

### Extract from a PDF

```python
from lipi.extractor import extract_unicode_text

result = extract_unicode_text("old_hindi_textbook.pdf")
print(result["has_encoding_issues"])   # True
print(result["detected_font_type"])    # "krutidev"
print(result["full_text"][:500])       # Clean Devanagari Unicode

# Repair damaged words as well. Recommended for Unicode Hindi PDFs
improved = extract_unicode_text(
        "old_hindi_textbook.pdf",
        second_stage="lexicon",
)
print(improved["backend"])                          # "pdftotext", "pypdfium2" or "pypdf"
print(improved["correction_stats"]["unresolved"])   # damaged words that were left alone
```

### Clean already-extracted raw text (no PDF required)

```python
from lipi import clean_extracted_text

raw_text = """स्वावामी जी ने ययाद दियया\nचिि ड़याँ और प्र श्न"""

result = clean_extracted_text(
        raw_text,
        correction_mode="safe",  # recommended default for bulk corpora
)

print(result["cleaned_text"])
# स्वामी जी ने याद दिया
# चिड़ियाँ और प्रश्न
print(result["correction_stats"]["unresolved"])
# damaged words left alone: [{"word": ..., "count": ..., "options": [...], "suggestion": ...}]
```

### Batch-clean a corpus you already extracted

```python
from lipi import clean_extracted_text

pages = [
        {"doc_id": "book-1", "page": 1, "raw_text": "..."},
        {"doc_id": "book-1", "page": 2, "raw_text": "..."},
        {"doc_id": "book-1", "page": 3, "raw_text": "..."},
]

context_texts = [page["raw_text"] for page in pages]

for page in pages:
        result = clean_extracted_text(
                page["raw_text"],
                correction_mode="safe",
                contextual_texts=context_texts,
                bootstrap_lexicon=True,
        )
        page["cleaned_text"] = result["cleaned_text"]
        page["artifacts_removed"] = result["artifacts_removed"]
```

This is the intended path when you already have text for lakhs of PDFs and want a safer first-pass cleanup without reopening each source file.

### Choose a correction mode

- `none`: conversion and fixed cleanup rules only.
- `safe` (default): a word is changed only when it is not a known word and exactly one repair gives a known word. The repairs are: remove a repeated sign, half letter, consonant or syllable; move a doubled `ि` to the next consonant; move `ि` behind its consonant when the PDF put it in front (`िलए` for `लिए`), and `र्` in front of its letter when the PDF put it after (`चचार्` for `चर्चा`); join a word that was split by a space; take out a piece that repeats the end of the word before it (`पृथ्वी ी`, `शब्द द`); remove U+FFFD after `ि`, `ं`, `ँ` or a syllable like `र्चा` (`वि�भाज्य`, `चर्चा�`). Everything else is left and reported. A plain letter that repeats (`नैनन`) may be a real word, so it is dropped only when the text has other damage, the word is long, or the result is a common word.
- `aggressive`: `safe`, then more repairs and fuzzy matches. In Unicode text they touch only words with a spelling that no Hindi word has. Some of them are guesses, so do not use it on text that nobody checks.

No mode changes a word that is in the word list. Add names and rare words with `lexicon_path="my_words.txt"` (any text file; every Hindi word in it counts).

### The word list

`src/lipi/data/hindi_freq.txt` has 123,099 words with their counts, made from [IndicCorp v2](https://huggingface.co/datasets/ai4bharat/IndicCorpV2) by AI4Bharat (CC0). [HINDI_FREQ_SOURCE.md](src/lipi/data/HINDI_FREQ_SOURCE.md) says how it was made.

### Run the regression harness over real samples

```python
from lipi.regression import run_regression_harness

report = run_regression_harness([
        "temp/jhkr102.pdf",
        "temp/ihkr101.pdf",
])
print(report["improved_pages"])
print(report["average_quality_delta"])
```

### Split a PDF

```python
from lipi.splitter import PDFSplitter

PDFSplitter.split_pdf(
    input_file  = "hindi_science_class10.pdf",
    output_dir  = "chapters/",
    page_ranges = [
        (1,  18, "Chapter1_ChemicalReactions"),
        (19, 40, "Chapter2_Acids"),
        (41, 65, "Chapter3_Metals"),
    ],
    prefix    = "HindiPDF_Sci10",
    unit_name = "Science",
)
```

### Detect encoding

```python
from lipi import HindiPreprocessor

has_issues, font_type = HindiPreprocessor.detect_encoding(raw_text)
# → (True, "krutidev")
```

---

## CLI

```bash
# Extract text from a PDF
lipi extract hindi.pdf

# Extract with optional second-stage lexicon correction
lipi extract hindi.pdf --second-stage lexicon

# Choose the reader for Unicode Hindi pages
lipi extract hindi.pdf --unicode-backend pypdfium2

# Extract with JSON output
lipi extract hindi.pdf --json

# Extract specific pages
lipi extract hindi.pdf --page-range 1-10

# Split a PDF
lipi split book.pdf --ranges "1-20:Ch1,21-45:Ch2" --output-dir chapters/

# Show PDF info
lipi info hindi.pdf

# Benchmark one or more PDFs page-by-page
lipi regress temp/jhkr102.pdf temp/ihkr101.pdf

# Opt in to a more aggressive contextual lexicon built from repeated clean tokens
lipi regress temp/jhkr102.pdf --bootstrap-lexicon
```

For already-extracted text, use `clean_extracted_text()` from Python and run it over your existing JSON / CSV / DB records.

---

## Scaling to large corpora (lakhs of pages)

The original regex-based corrector is fast but hard to scale beyond moderate corpora because its rules apply destructively. Lipi has an opt-in pipeline designed for production use without breaking the existing `clean_extracted_text` API.

### 1. Candidate-generator architecture (`lipi.candidates`)

Every per-token rule emits one or more `Candidate` transforms (each carrying a `confidence` and a `reason`). A scorer picks the winner using an external `ScoringContext` (lexicon + frequency + optional LM). The original token is always a candidate, so a spurious rule fire can be vetoed by the lexicon.

```python
from lipi.candidates import correct_text, build_lexicon_context

context = build_lexicon_context(lexicon={"जन्म", "रुककर"})
cleaned, stats = correct_text("जन््मम और रुककर", context=context)
# cleaned == "जन्म और रुककर"  — real geminate preserved, artefact collapsed
```

### 2. SymSpell-backed corrector (`lipi.symspell_corrector`)

O(1) lookups against a frequency-weighted Hindi dictionary. Use this when fuzzy correction over millions of tokens is too slow with `HindiLexiconCorrector`.

```python
from lipi.symspell_corrector import SymSpellHindiCorrector
corrector = SymSpellHindiCorrector.from_default_dictionary(max_dictionary_edit_distance=2)
cleaned, stats = corrector.correct("स्वतंत्रता के बारे मे")
```

Build a real frequency dictionary from your own corpus:

```bash
python tools/build_frequency_lexicon.py corpus/*.txt -o my_hindi_freq.txt --min-count 5
```

### 3. Optional KenLM character LM tiebreaker (`lipi.lm`)

Char-3gram model used only as a tiebreaker between near-equal candidates. Auto-downloads to `~/.cache/lipi/` on first use (override path via `LIPI_CACHE_DIR`, URL via `LIPI_LM_URL`). Train your own with:

```bash
python tools/train_kenlm.py corpus/*.txt -o hindi_char_3gram.arpa --order 3
```

### 4. Parallel batch processor (`lipi.batch`)

Pool-based multiprocessing over a directory of pre-extracted text files. Each worker initialises its corrector once and reuses it across files.

```bash
lipi correct-corpus ./extracted_text \
    -o cleaned_corpus.jsonl \
    --correction-mode safe \
    --use-symspell \
    --workers 8
```

Output is JSONL — one row per file with `cleaned_text`, byte-level diff stats, and any per-file errors. Pipe into `jq` or DuckDB for triage.

### 5. ML fallback for the last 5% (`lipi.ml_fallback`)

For low-confidence tokens that none of the above could resolve, route them through a transformer (default: `ai4bharat/IndicBART`). This is heavy (~500 MB model, CPU-slow) and is intended only for the small subset of tokens flagged by upstream layers.

```python
from lipi.ml_fallback import IndicBARTSpellCorrector
fallback = IndicBARTSpellCorrector()
fixed = fallback.correct_token("परराधीनता", context_left="महान राष्ट्र की", context_right="के दिनों")
```

### Putting it together

| Layer                              | Cost          | When to enable                                         |
|------------------------------------|---------------|--------------------------------------------------------|
| `clean_extracted_text` (default)   | Cheap         | Always — handles legacy fonts + safe normalisation     |
| `lipi.candidates.correct_text`     | Cheap         | When you have a domain lexicon to enforce              |
| `SymSpellHindiCorrector`           | Medium        | Corpus-wide fuzzy correction over millions of tokens   |
| `CharKenLM` tiebreaker             | Medium        | When two candidates score equally and damage is costly |
| `lipi.batch.run_batch`             | Scales to CPU | Anything > a few hundred files                         |
| `IndicBARTSpellCorrector`          | Heavy         | The final 5% of low-confidence tokens                  |

---

## Flask Web UI

```bash
pip install "lipi-aparsoft[flask]"
python web/flask_app.py
# → http://localhost:5000
```

Features:
- Upload & preview PDF info (page count, size, encoding detection)
- Single PDF splitting with named ranges
- Batch directory processing with JSON config
- Hindi text extraction with smart presentation: raw-vs-cleaned comparison for Hindi legacy/scrambled pages, and a neutral single extracted-text view for English / Latin chunks
- Conversion summary badges (legacy detected, text changed, etc.)
- JSON config editor
- Output file browser with download/delete

Single-PDF extraction behavior:
- Legacy or scrambled Hindi pages: show the exact raw output of the PDF reader first, then the cleaned `lipi-aparsoft` output.
- English / Latin chunks: keep the direct `pypdf` extraction and suppress fake KrutiDev / Chanakya conversion framing.

---

## Project structure

```
lipi/
├── src/lipi/
│   ├── __init__.py              # Public API: HindiPreprocessor, HindiLexiconCorrector, run_regression_harness
│   ├── preprocessor.py          # Convert + detect + post-process
│   ├── _latin.py                # Finds links, e-mail addresses and English in legacy-font text
│   ├── extractor.py             # PDF text extraction + optional lexicon stage
│   ├── pdf_backends.py          # pdftotext / pypdfium2 for Unicode Hindi pages
│   ├── wordlist.py              # The bundled word list and what counts as a known word
│   ├── repair.py                # Word-list-gated repair of damaged words
│   ├── correction.py            # HindiLexiconCorrector (repairs, then optional fuzzy matching)
│   ├── text_pipeline.py         # Clean already-extracted raw text (safe/aggressive modes)
│   ├── regression.py            # Page-by-page quality harness with quality metrics
│   ├── splitter.py              # PDF splitting + batch processing
│   ├── cli.py                   # Command-line interface (extract, split, info, regress)
│   ├── _quality.py              # Garbage text detection (character ratio analysis)
│   ├── _lexicon.py              # Textbook words added to the list by hand
│   ├── data/hindi_freq.txt      # 123,099 Hindi words with counts (CC0)
│   └── mappings/
│       ├── __init__.py          # FONT_MAPPINGS merged dict
│       ├── krutidev.py          # KrutiDev → Unicode base table
│       ├── chanakya.py          # Chanakya → Unicode table
│       └── walkman_chanakya.py  # Walkman-Chanakya905 overrides
├── web/
│   ├── flask_app.py             # Flask web UI (smart extraction comparison + English chunk fallback)
│   └── templates/               # HTML templates
├── tests/
│   ├── test_mappings.py         # Mapping tables: loading, merging, value validation
│   ├── test_preprocessor.py     # Detection, conversion, i-matra reorder, post-process repairs
│   ├── test_extractor.py        # Quality gate, file-not-found, generic cleanup on non-legacy PDFs
│   ├── test_damaged_words.py    # Damaged words from real PDFs, and real words that must stay
│   ├── test_repair.py           # Repair rules and the word list
│   ├── test_latin_text.py       # Links, e-mail addresses and English in legacy-font text
│   ├── test_pdf_backends.py     # pdftotext, pypdfium2, and neither
│   ├── test_correction.py       # Lexicon corrector: token correction, suspicious token detection
│   ├── test_regression.py       # Quality metrics: quality_index, lexicon_hit_rate, artifact counts
│   ├── test_splitter.py         # Parse ranges, config validation, split files, PDF info
│   └── test_flask_app.py        # Flask route tests
├── pyproject.toml
└── README.md
```

---

## How the Hindi encoding fix works

```
PDF file (KrutiDev font)
        |
        v
pypdf.extract_text()   <- returns garbled ASCII: "osQ kjk Fk dj jgk gS"
        |
        v
detect_encoding()      <- heuristic: low Devanagari ratio + KrutiDev fingerprints
        |
        v
convert()              <- longest-match-first substitution using char mapping table
        |
        v
post_process()         <- generic Unicode cleanup:
                           - remove doubled matras (ाा→ा)
                           - fix mark-spacing (consonant SPACE matra → consonant+matra)
                           - fix halant-spacing (् SPACE consonant → ्consonant)
                           - fix duplicate consonant+i-matra (कक→कि, ववक→विक)
                           - fix श्श्ि → श्चि
                           - fix decomposed nukta+i (डड़→ड़ि)
                           - collapse duplicated auxiliaries (हैहै→है)
                           - fix common words (अौर→और, अार→आर)
        |
        v
lexicon second stage   <- optional for legacy or scrambled Hindi PDF paths:
  (HindiLexiconCorrector)
                           - leave every known word alone
                           - repair a word when exactly one repair gives a known word
                           - legacy fonts only: closest known word for tokens still damaged
        |
        v
Unicode text: "के ारा थ कर रहा है"  <- ~85-92% accuracy (improves with lexicon stage)
```

## Raw text pipeline

When you no longer have the PDF and only have extracted text, the pipeline is simpler:

```text
raw extracted text
        |
        v
detect_encoding() / detect_scrambled_devanagari()
        |
        v
clean characters     <- strip control and zero-width characters (mode none: fixed rules)
        |
        v
lexicon stage        <- safe (default) or aggressive; every change is checked against the list
        |
        v
cleaned Hindi text + diagnostics (artifacts removed, correction stats)
```

This is exactly what `clean_extracted_text()` wraps.

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines on adding font mappings and contributing code.

### Development setup

```bash
git clone https://github.com/aparsoft/lipi.git
cd lipi
pip install -e ".[dev]"
pytest
```

> **Install from PyPI:** `pip install lipi-aparsoft`
> **Python import:** `from lipi import HindiPreprocessor` (import name is `lipi`, not `lipi-aparsoft`)

---

## Acknowledgements

- Built on [`pypdf`](https://github.com/py-pdf/pypdf) for PDF manipulation
- Hindi word list from [IndicCorp v2](https://huggingface.co/datasets/ai4bharat/IndicCorpV2) by AI4Bharat (CC0)
- KrutiDev mapping tables cross-referenced against community resources at [rajbhasha.net](https://rajbhasha.net)
- Inspired by countless developers who hit the "Hindi PDF gibberish" problem on GitHub Issues and Stack Overflow

---

## License

MIT © [Aparsoft Private Limited](https://aparsoft.com)

---

*Aparsoft builds AI-powered EdTech tools for Indian schools and students. Our flagship product [Apar AI LMS](https://aparailms.com) delivers Hindi curriculum-aligned content to schools across India. This toolkit is part of our internal content processing pipeline, open-sourced for the community.*
