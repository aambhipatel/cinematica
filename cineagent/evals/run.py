"""Recreate the scorecard on a dedicated synthetic catalog without live LLM calls."""

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree

from cineagent.db.store import connect
from scripts.seed_sample import seed

from .agents import rag, routing
from .benchmark import benchmark
from .metrics import parsing


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--offline", action="store_true", help="Substitute hashed vectors for MiniLM"
    )
    args = parser.parse_args()
    os.environ["MOCK_LLM"] = "1"
    os.environ["EMBEDDINGS"] = "mock" if args.offline else "local"
    print("Parsing (20)", parsing("parsing20"))
    print("Parsing (68)", parsing())
    print("Routing (20)", routing())
    with tempfile.TemporaryDirectory() as tmp:
        with connect(Path(tmp) / "sample.db") as db:
            seed(db)
            db.commit()
            print("RAG (30)", rag(db))
        print("Retrieval (36)", benchmark())
        report = Path(tmp) / "safety.xml"
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "tests/test_email.py",
                "tests/test_safety.py",
                "--junitxml",
                str(report),
            ],
            check=False,
        )
        checks = ElementTree.parse(report).findall(".//testcase")
        passed = sum(
            all(c.find(tag) is None for tag in ["skipped", "error", "failure"])
            for c in checks
        )
        print("Safety", passed, "of", len(checks))
        result.check_returncode()


if __name__ == "__main__":
    main()
