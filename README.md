# DataLens

[![Tests](https://github.com/VishwasPrabhakara/datalens/actions/workflows/tests.yml/badge.svg)](https://github.com/VishwasPrabhakara/datalens/actions/workflows/tests.yml)
[![Live Demo](https://img.shields.io/badge/Live_Demo-Streamlit-FF4B4B?logo=streamlit&logoColor=white)](https://vishwas-datalens-chat-with-database.streamlit.app/)
[![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)](https://www.python.org/)

Natural-language analytics over relational databases using hybrid schema
retrieval, constrained SQL generation, validation, correction retries, and
automatic visualizations.

[Live demo](https://vishwas-datalens-chat-with-database.streamlit.app/) |
[Security notes](SECURITY.md)

![DataLens architecture](architecture.svg)

## What It Demonstrates

- Database schema profiling and document construction at connection time
- Adaptive schema selection: the full schema for small databases (≤20 tables), hybrid FAISS + BM25 retrieval with Reciprocal Rank Fusion above that
- Gemini-based SQL generation grounded in retrieved tables and columns
- A read-only SQL policy enforced with `sqlglot`
- Database-aware validation with `EXPLAIN` before execution
- Error-guided correction for failed generations, with bounded retries
- Result-size limits, heuristic chart selection, and generated summaries
- Offline unit tests, GitHub Actions CI, and a 96-question benchmark with ablations, including a 208-table stress test

This is a portfolio project and experimental analytics assistant, not a
production database administration tool.

## Pipeline

| Component | Responsibility |
|---|---|
| `SchemaProfiler` | Inspects tables, columns, and sample rows; generates table descriptions |
| `SchemaRetriever` | Sends every table for small schemas; otherwise combines semantic and keyword retrieval |
| `SQLAgent` | Generates one SQL query using the retrieved schema context |
| `Validator` | Rejects non-read-only or multi-statement SQL, then runs `EXPLAIN` |
| `Correction loop` | Sends validation feedback back to the SQL agent for up to three attempts |
| `InsightAgent` | Executes validated SQL, caps results, selects a chart, and creates a summary |

## Safety Boundary

DataLens accepts a single read-only query. It rejects DML, DDL, transactions,
administrative commands, and multiple statements. Returned result sets are
capped at 1,000 rows.

Application checks are not a substitute for database permissions. Use a
dedicated read-only account with access limited to approved schemas. Schema
metadata, sampled rows, and some query-result previews are sent to Google
Gemini. Do not use confidential, regulated, personal, or production data in
the public demo.

See [SECURITY.md](SECURITY.md) for the complete data-handling guidance.

## Evaluation

96 natural-language questions over two public databases (55 Chinook, 41
Northwind), each tagged easy / medium / hard. Every generated query is executed
and its result compared with a reference query's result (row and column order
ignored, values compared at 6 decimal places). All reference queries were
checked to return non-empty, tie-free answers.

Three configurations are compared:

- **Baseline** — the full schema in one prompt, a single attempt, no correction.
- **DataLens top-5** — hybrid retrieval of 5 tables + up to 3 correction rounds.
- **DataLens adaptive** — the full schema when a database has ≤20 tables,
  retrieval above that, correction loop in both cases (current default).

Single runs in December 2026 with `gemini-2.5-flash` and `gemini-embedding-001`.

### Small schemas (Chinook 11 tables, Northwind 13 tables)

| Configuration | Exact result match | Hard questions | Avg latency |
|---|---:|---:|---:|
| Baseline | 90/96 (93.8%) | 19/22 (86%) | 0.7–1.5 s |
| DataLens top-5 | 87/96 (90.6%) | 16/22 (73%) | 1.1–1.8 s |
| **DataLens adaptive** | **92/96 (95.8%)** | **20/22 (91%)** | 0.8–1.6 s |

Top-5 retrieval dropped tables that multi-join questions needed (for example
`Genre` or `"Order Details"`), and the model returned `NO_ANSWER`. Sending the
whole schema fixed every one of those cases. On Northwind the correction loop
raised valid SQL from 85% to 93% in the top-5 run.

### Large-schema stress test (208 tables)

Chinook and Northwind were merged with 184 distractor tables from the public
[Spider](https://yale-lily.github.io/spider) databases
(`scripts/build_large_schema_db.py`; Spider's own Chinook copy is excluded).
The same 96 questions were asked.

| Configuration | Exact result match | Hard questions | Avg latency |
|---|---:|---:|---:|
| **Baseline (all 208 tables in the prompt)** | **81/96 (84.4%)** | 15/22 (68%) | 1.8 s |
| DataLens, retrieval top-5 | 71/96 (74.0%) | 10/22 (45%) | 1.1 s |
| DataLens, retrieval top-10 | 76/96 (79.2%) | 10/22 (45%) | 1.3 s |

What this shows, honestly:

- **Retrieval is the current bottleneck at scale.** Similarity search finds
  tables named in the question (`Genre`, `Track`, `Customer`) but misses the
  bridge tables needed to join them (`Invoice`, `InvoiceLine`), so hard
  questions fail. A larger `k` helped Chinook (34 → 42) but hurt Northwind
  (37 → 34) by adding unrelated tables.
- **The full-schema prompt stayed more accurate**, at roughly 1.7× the latency
  and far more prompt tokens, and it began making syntax errors (e.g. quoting
  `"Order Details"`). It would not scale to schemas that exceed the context window.
- **Caveat:** Chinook and Northwind both contain customer and employee tables,
  so a few easy questions (e.g. "How many customers are there?") are genuinely
  ambiguous in the merged database and affect every configuration.
- **Next step (not yet implemented):** foreign-key graph expansion — add the
  tables on join paths between retrieved tables. The merged database already
  carries the foreign keys this needs.

### Known limits of the evaluation

- Single runs; LLM output and latency vary between runs.
- Exact-match scoring is strict about output shape. Several "failures" are
  correct answers in a different form (e.g. `"Margaret Park"` vs separate
  first/last-name columns, or an extra revenue column).
- Two well-known sample databases, not a general claim of text-to-SQL accuracy.

### Reproduce

```powershell
$env:GOOGLE_API_KEY="your-key"
python -m scripts.run_benchmark                                   # Chinook, DataLens
python -m scripts.run_benchmark --mode baseline                   # Chinook, baseline
python -m scripts.run_benchmark --database northwind.db --questions benchmarks/northwind_questions.json

# Large-schema stress test: download the Spider databases into spider_data/ first
python -m scripts.build_large_schema_db --extra "spider_data/database/*/*.sqlite" --output large_schema_v2.db
python -m scripts.run_benchmark --database large_schema_v2.db --questions benchmarks/chinook_questions.json --top-k 10
```

Results are written to `benchmark_results/` (one JSON per database, question
set and mode, with a per-difficulty breakdown) and are ignored by Git.

## Run Locally

Requirements:

- Python 3.11+
- A Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey)

```powershell
git clone https://github.com/VishwasPrabhakara/datalens.git
cd datalens
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
streamlit run app.py
```

Add your API key to `.env`, then open `http://localhost:8501`.
Use a Gemini API key created in Google AI Studio. Current authorization keys
start with `AQ.`; older standard keys commonly start with `AIza`.

The app supports the bundled Chinook database, uploaded SQLite files, and
SQLAlchemy connection URIs. Non-SQLite databases require the appropriate
Python database driver to be installed separately.

## Tests

The automated tests do not call Gemini. They cover the SQL policy, semantic
validation, correction-loop behavior, query execution, and result-size cap.

```powershell
python -m pip install -r requirements-dev.txt
pytest
```

GitHub Actions runs the same test suite on every push and pull request.
Scripts under `scripts/manual_*.py` are optional Gemini-backed integration
checks.

## Project Layout

```text
datalens/
|-- .github/workflows/tests.yml
|-- benchmarks/chinook_questions.json
|-- scripts/
|   |-- run_benchmark.py
|   `-- manual_*.py
|-- tests/
|   |-- test_insight.py
|   |-- test_loop.py
|   `-- test_validator.py
|-- app.py
|-- datalens.py
|-- schema_profiler.py
|-- retrieval.py
|-- agents.py
|-- validator.py
|-- loop.py
|-- insight.py
|-- prompts.py
|-- chinook.db
|-- architecture.svg
|-- SECURITY.md
`-- requirements.txt
```

## Stack

Python, Streamlit, Gemini, LangChain, FAISS, BM25, SQLAlchemy, sqlglot,
pandas, Plotly, and pytest.

## Author

Built by [Vishwas Prabhakara](https://github.com/VishwasPrabhakara), Project
Assistant (AIML) at the Indian Institute of Science.

## License

[MIT](LICENSE)
