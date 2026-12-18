"""Repeatable fictional catalog. Theme families also provide relevance labels."""

import argparse
import random

from cineagent.db.store import connect, initialize, insert_title

THEMES = [
    (
        "Orbit",
        "science fiction",
        "A lonely astronaut drifts through deep space in a slow-burn study of isolation.",
    ),
    (
        "Ledger",
        "thriller",
        "A bank detective uncovers fraud during a dangerous heist in a city of secrets.",
    ),
    (
        "Harvest",
        "drama",
        "A farming family confronts grief and inheritance after a drought destroys their crops.",
    ),
    (
        "Lantern",
        "horror",
        "Ghosts haunt an abandoned mansion where siblings hear whispers from the attic.",
    ),
    (
        "Tempo",
        "music",
        "A jazz pianist and a drummer form a band and play their first concert.",
    ),
    (
        "Harbor",
        "romance",
        "Two former lovers reunite in a coastal village for a second chance at love.",
    ),
    (
        "Summit",
        "adventure",
        "Climbers face a blizzard while trying to survive on a snowy mountain.",
    ),
    (
        "Verdict",
        "crime",
        "A lawyer defends an innocent prisoner during a tense courtroom trial.",
    ),
    (
        "Pantry",
        "comedy",
        "A clumsy chef causes hilarious mistakes in a chaotic restaurant kitchen.",
    ),
    (
        "Reef",
        "documentary",
        "Marine scientists study coral bleaching and protect endangered ocean wildlife.",
    ),
    (
        "Crown",
        "fantasy",
        "A young wizard uses magic to rescue a kingdom from an ancient dragon.",
    ),
    (
        "Circuit",
        "action",
        "Rival racing drivers battle through a high speed car chase across a desert.",
    ),
]
PLACES = [
    "Oslo",
    "Lima",
    "Kyoto",
    "Cairo",
    "Berlin",
    "Lisbon",
    "Nairobi",
    "Seoul",
    "Delhi",
    "Rome",
    "Vienna",
    "Havana",
    "Sydney",
    "Taipei",
    "Boston",
    "London",
]


def seed(db, count=2000):
    initialize(db, "sample")
    rng = random.Random(41)
    for i in range(count):
        stem, genre, premise = THEMES[i % len(THEMES)]
        title = stem + " " + str(i // len(THEMES) + 1)
        kind = rng.choice(["movie", "tv", "movie"])
        year = rng.randint(1960, 2025)
        director = rng.randrange(60)
        place = rng.choice(PLACES)
        lang, country = rng.choice(
            [("en", "US"), ("en", "GB"), ("fr", "FR"), ("es", "ES"), ("ja", "JP")]
        )
        genres = (
            genre + "," + rng.choice(["mystery", "history", "family", "war", "western"])
        )
        overview = premise + " The story begins in " + place + " in " + str(year) + "."
        imdb = "sample" + str(i + 1)
        people = [
            (director, "Director " + str(director), "director"),
            (100 + i % 137, "Actor " + str(i % 137), "cast"),
            (300 + i % 25, "Editor " + str(i % 25), "crew"),
        ]
        reviews = {
            "summary": overview,
            "review": "In "
            + title
            + ", the opening scene takes place in "
            + place
            + ". The recurring symbol is a "
            + rng.choice(
                ["red compass", "paper crane", "brass key", "silver bell", "blue kite"]
            )
            + ".",
        }
        tid = insert_title(
            db,
            (
                imdb,
                i + 1,
                kind,
                title,
                year,
                rng.randint(45, 180),
                genres,
                overview,
                round(rng.uniform(4, 9.9), 1),
                rng.randrange(90000),
                rng.randrange(500),
                lang,
                country,
            ),
            people,
            reviews,
        )
        if tid and i % 3 == 0:
            db.execute(
                "INSERT INTO awards VALUES(?,?,?,?,?,?)",
                (
                    imdb,
                    "Academy Awards",
                    ["Picture", "Sound", "Editing"][(i // 3) % 3],
                    year + 1,
                    title,
                    int(i % 5 == 0),
                ),
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=2000)
    parser.add_argument("--db", default="data/sample.db")
    args = parser.parse_args()
    with connect(args.db) as db:
        seed(db, args.count)
        print("Sample titles", db.execute("SELECT count(*) FROM titles").fetchone()[0])
