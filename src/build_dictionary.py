"""Build the embedded SQLite dictionary from the upstream ECDICT CSV."""
import csv
from pathlib import Path
import sqlite3
import sys


def build(source, destination):
    with source.open(encoding="utf-8-sig", newline="") as stream, sqlite3.connect(destination) as db:
        db.execute("CREATE TABLE IF NOT EXISTS words(word TEXT PRIMARY KEY, phonetic TEXT, meaning TEXT) WITHOUT ROWID")
        db.executemany(
            "INSERT OR IGNORE INTO words VALUES(?,?,?)",
            ((entry["word"].strip().casefold(), entry["phonetic"].strip(),
              entry["translation"].replace(r"\n", "\n").strip())
             for entry in csv.DictReader(stream) if entry["word"].strip() and entry["translation"].strip()),
        )
        count = db.execute("SELECT count(*) FROM words").fetchone()[0]
        if count < 10000:
            raise ValueError(f"Expected the full ECDICT dataset, got {count} entries")
        print(f"{count:,} entries")


if __name__ == "__main__":
    build(*map(Path, sys.argv[1:]))
