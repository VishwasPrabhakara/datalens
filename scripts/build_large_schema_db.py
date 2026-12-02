"""Build a large-schema stress-test database for the benchmark.

Copies Chinook and Northwind unchanged (so their benchmark questions still
run) and adds every table from extra public SQLite databases (e.g. the Spider
dataset) as distractors. A distractor whose name clashes with an existing
table is prefixed with its source database name.

    python -m scripts.build_large_schema_db --extra "D:/spider_data/database/*/*.sqlite"
"""
from __future__ import annotations

import argparse
import glob
import re
import sqlite3
from pathlib import Path

CORE = ["chinook.db", "northwind.db"]


def copy_tables(dst: sqlite3.Connection, src_path: str, taken: set[str], prefix_on_clash: bool) -> int:
    dst.execute("ATTACH DATABASE ? AS src", (src_path,))
    copied = 0
    try:
        tables = dst.execute(
            "SELECT name, sql FROM src.sqlite_master WHERE type = 'table' "
            "AND name NOT LIKE 'sqlite_%' AND sql IS NOT NULL"
        ).fetchall()
        for name, ddl in tables:
            new = name
            if name.lower() in taken:
                if not prefix_on_clash:
                    raise RuntimeError(f"core table clash: {name}")
                new = f"{Path(src_path).stem}_{name}"
                if new.lower() in taken:
                    continue
            if new != name:  # swap only the table name in the CREATE TABLE header
                ddl = re.sub(
                    r'^\s*CREATE\s+TABLE\s+(IF\s+NOT\s+EXISTS\s+)?'
                    r'("[^"]+"|`[^`]+`|\[[^\]]+\]|[^\s(]+)',
                    f'CREATE TABLE "{new}"', ddl, count=1, flags=re.IGNORECASE,
                )
            dst.execute(ddl)
            dst.execute(f'INSERT INTO main."{new}" SELECT * FROM src."{name}"')
            taken.add(new.lower())
            copied += 1
        dst.commit()
    finally:
        dst.rollback()  # a failed copy leaves a transaction that blocks DETACH
        dst.execute("DETACH DATABASE src")
    return copied


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--extra", required=True, help="glob of extra .sqlite/.db files")
    parser.add_argument("--output", default="large_schema.db")
    parser.add_argument("--max-tables", type=int, default=200)
    args = parser.parse_args()

    out = Path(args.output)
    if out.exists():
        out.unlink()
    dst = sqlite3.connect(out)
    taken: set[str] = set()
    total = sum(copy_tables(dst, db, taken, prefix_on_clash=False) for db in CORE)
    for db in sorted(glob.glob(args.extra)):
        if total >= args.max_tables:
            break
        # Spider ships its own Chinook copy; a duplicate would make questions ambiguous.
        if Path(db).stem.lower().startswith(("chinook", "northwind")):
            continue
        try:
            total += copy_tables(dst, db, taken, prefix_on_clash=True)
        except sqlite3.Error as exc:  # a few public dumps have broken DDL; skip them
            print(f"skipped {db}: {exc}")
    dst.execute("VACUUM")
    dst.close()
    print(f"Wrote {out} with {total} tables")


if __name__ == "__main__":
    main()
