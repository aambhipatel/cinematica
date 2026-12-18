"""Adapt the adjacent Cinematica nomination export without modifying it."""

import csv
import json
from pathlib import Path

if __name__ == "__main__":
    path = Path("data/awards.csv")
    path.parent.mkdir(exist_ok=True)
    with path.open("x", encoding="utf8", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["imdb_id", "ceremony", "category", "year", "nominee", "won"])
        for row in json.loads(
            Path("../oscar-nominations.json").read_text(encoding="utf8")
        ):
            for film in row["movies"] or [{}]:
                writer.writerow(
                    [
                        film.get("imdb_id"),
                        "Academy Awards",
                        row["category"],
                        row["year"],
                        ", ".join(row["nominees"]),
                        row["won"],
                    ]
                )
