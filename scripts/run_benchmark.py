"""Run the public Chinook text-to-SQL benchmark.

Requires GOOGLE_API_KEY. Writes aggregate and per-question JSON without
including credentials or private database content.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

from agents import SQLAgent
from loop import MAX_RETRIES, generate_with_correction
from retrieval import TOP_K_RETRIEVE, SchemaRetriever
from schema_profiler import SchemaProfiler
from validator import Validator


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", default="chinook.db")
    parser.add_argument(
        "--questions",
        type=Path,
        default=Path("benchmarks/chinook_questions.json"),
    )
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument(
        "--mode",
        choices=["datalens", "baseline"],
        default="datalens",
        help="datalens = hybrid schema retrieval + correction loop; "
        "baseline = full schema in one prompt, single attempt, no correction",
    )
    parser.add_argument("--top-k", type=int, default=TOP_K_RETRIEVE)
    args = parser.parse_args()
    if args.output is None:
        stem = Path(args.database).stem
        question_set = args.questions.stem.removesuffix("_questions")
        if question_set != stem:  # e.g. chinook questions on large_schema.db
            stem = f"{stem}_{question_set}"
        if args.mode == "datalens" and args.top_k != TOP_K_RETRIEVE:
            stem = f"{stem}_k{args.top_k}"
        args.output = Path(f"benchmark_results/{stem}_{args.mode}.json")
    return args


def canonical_rows(df: pd.DataFrame) -> list[tuple[str, ...]]:
    normalized = df.astype(object)
    # By position, not name: self-joins can return duplicate column names.
    for i in range(df.shape[1]):
        column = df.iloc[:, i]
        if pd.api.types.is_numeric_dtype(column):
            normalized.iloc[:, i] = column.map(
                lambda value: "" if pd.isna(value) else f"{float(value):.6f}"
            )
        else:
            normalized.iloc[:, i] = column.fillna("").astype(str).str.strip()
    # Values sorted within each row so column order does not affect the match.
    return sorted(
        tuple(sorted(row))
        for row in normalized.astype(str).itertuples(index=False, name=None)
    )


def execute(engine, sql: str) -> pd.DataFrame:
    with engine.connect() as conn:
        return pd.read_sql(text(sql), conn)


def validate_api_key(api_key: str | None) -> str:
    if not api_key:
        raise RuntimeError(
            "GOOGLE_API_KEY is required. Create a Gemini API key in Google AI "
            "Studio and add it to .env."
        )
    api_key = api_key.strip()
    if not api_key.startswith(("AIza", "AQ.")):
        raise RuntimeError(
            "GOOGLE_API_KEY does not look like a Gemini API key. Current "
            "Google AI Studio authorization keys start with 'AQ.'; older "
            "standard keys commonly start with 'AIza'."
        )
    return api_key


def main():
    args = parse_args()
    load_dotenv()
    api_key = validate_api_key(os.getenv("GOOGLE_API_KEY"))

    # SQLite silently creates an empty file for a missing path; fail loudly instead.
    if not Path(args.database).is_file() or Path(args.database).stat().st_size == 0:
        raise RuntimeError(f"Database file missing or empty: {args.database}")
    cases = json.loads(args.questions.read_text(encoding="utf-8"))
    engine = create_engine(f"sqlite:///{args.database}")
    profiler = SchemaProfiler(args.database, api_key=api_key)
    profiler.profile()
    baseline = args.mode == "baseline"
    retriever = None if baseline else SchemaRetriever(profiler.documents, api_key, k=args.top_k)
    agent = SQLAgent(api_key)
    validator = Validator(engine, dialect="sqlite")

    rows = []
    for case in cases:
        started = time.perf_counter()
        docs = profiler.documents if baseline else retriever.retrieve(case["question"])
        generated = generate_with_correction(
            case["question"],
            docs,
            agent,
            validator,
            dialect="sqlite",
            max_retries=0 if baseline else MAX_RETRIES,
        )
        latency = time.perf_counter() - started
        first_attempt_valid = bool(
            generated.attempts and generated.attempts[0].validation.ok
        )
        execution_ok = False
        result_match = False
        error = generated.error

        if generated.ok and generated.sql:
            try:
                actual = execute(engine, generated.sql)
                expected = execute(engine, case["reference_sql"])
                execution_ok = True
                result_match = canonical_rows(actual) == canonical_rows(expected)
            except Exception as exc:
                error = str(exc)

        rows.append(
            {
                "id": case["id"],
                "difficulty": case.get("difficulty", "unrated"),
                "question": case["question"],
                "retrieved_tables": [
                    doc.metadata.get("table_name", "") for doc in docs
                ],
                "first_attempt_valid": first_attempt_valid,
                "final_valid": generated.ok,
                "execution_ok": execution_ok,
                "result_match": result_match,
                "corrections": generated.n_corrections,
                "latency_seconds": round(latency, 3),
                "generated_sql": generated.sql,
                "error": error,
            }
        )
        print(
            f"{case['id']}: valid={generated.ok} execute={execution_ok} "
            f"match={result_match} corrections={generated.n_corrections}"
        )

    total = len(rows)
    summary = {
        "questions": total,
        "first_attempt_valid_rate": sum(r["first_attempt_valid"] for r in rows) / total,
        "final_valid_rate": sum(r["final_valid"] for r in rows) / total,
        "execution_success_rate": sum(r["execution_ok"] for r in rows) / total,
        "result_match_rate": sum(r["result_match"] for r in rows) / total,
        "average_corrections": sum(r["corrections"] for r in rows) / total,
        "average_latency_seconds": sum(r["latency_seconds"] for r in rows) / total,
    }
    summary["mode"] = args.mode
    summary["result_match_by_difficulty"] = {
        level: {
            "questions": len(group),
            "result_match_rate": sum(r["result_match"] for r in group) / len(group),
        }
        for level in sorted({r["difficulty"] for r in rows})
        for group in [[r for r in rows if r["difficulty"] == level]]
    }
    payload = {"summary": summary, "results": rows}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
