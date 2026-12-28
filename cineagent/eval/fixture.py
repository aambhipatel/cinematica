"""Fixed fictional metadata for evaluation, including deliberate boundary ties."""

from cineagent.db.store import initialize, insert_title

# Real title strings exercise parsing. All other values are controlled test data.
TITLES = [
    (
        "Inception",
        2010,
        "science fiction,thriller",
        "Dream agents enter a shared mind.",
    ),
    (
        "Interstellar",
        2014,
        "science fiction,drama",
        "Space explorers face isolation beyond a wormhole.",
    ),
    ("The Matrix", 1999, "science fiction,action", "A hacker escapes a virtual world."),
    ("Tenet", 2020, "action,thriller", "Agents race against reversed time."),
    ("Dark", 2017, "mystery,crime", "A town investigates missing children."),
    ("The Thing", 1982, "horror,science fiction", "An isolated crew fears an alien."),
    ("The Thing", 2011, "horror", "A remote station discovers an alien."),
    ("The Good, the Bad and the Ugly", 1966, "western", "Rivals search for gold."),
    ("Truth or Dare", 2018, "horror", "A dangerous game traps friends."),
    (
        "Scott Pilgrim vs. the World",
        2010,
        "comedy,action",
        "A musician battles romantic rivals.",
    ),
    ("North", 2000, "drama", "A sailor returns home."),
    ("South", 2001, "drama", "A sailor leaves home."),
    ("East", 1998, "drama", "Two musicians cross a desert."),
    ("West", 2015, "drama", "A family reunites at sea."),
    ("Marble", 2012, "drama,comedy", "A family opens a theater."),
    ("Glass", 1997, "thriller", "A detective pursues a thief."),
    ("Slate", 1991, "thriller", "A detective investigates a dream."),
    ("River", 1999, "comedy", "A musician searches for a lost boat."),
    ("Lantern", 2013, "crime,drama", "A police officer returns home."),
    ("Harbor", 2009, "crime", "A thief escapes by boat."),
    ("Bridge", 2005, "crime", "A crew plans a robbery."),
    ("Cedar", 2013, "crime", "A detective follows a suspect."),
    ("Ash", 2012, "crime", "A city investigates a robbery."),
    ("Thistle", 2016, "mystery", "A family searches for a missing child."),
    ("Meteor", 2003, "science fiction", "A space crew discovers a wormhole."),
    ("Eclipse", 2006, "science fiction", "A pilot experiences isolation in space."),
    ("Blue", 2004, "comedy", "A group of friends start a band."),
    ("Green", 2012, "drama", "A musician returns to a small town."),
    ("Fog", 1994, "thriller", "A mountain guide loses a map."),
    ("Dawn", 2010, "drama", "A young sailor crosses a river."),
]


def populate(db):
    initialize(db, "sample")
    for i, (title, year, genres, overview) in enumerate(TITLES, 1):
        kind = "tv" if i in (5, 21, 22, 23, 24) else "movie"
        language, country = {18: ("fr", "FR"), 27: ("fr", "FR"), 28: ("ja", "JP")}.get(
            i, ("en", "US")
        )
        rating = {11: 7.0, 12: 7.1, 13: 6.9, 14: 9.9, 15: 9.8}.get(
            i, 6.5 + (i % 9) * 0.3
        )
        runtime = {11: 150, 12: 149, 13: 151, 14: 120}.get(i, 80 + i * 2)
        credits = [(1, "Christopher Nolan", "director")] if i in (1, 2, 4) else []
        if i == 3:
            credits.append((2, "Keanu Reeves", "cast"))
        imdb = f"tt{i:07d}"
        insert_title(
            db,
            (
                imdb,
                i,
                kind,
                title,
                year,
                runtime,
                genres,
                overview,
                rating,
                i * 100,
                i,
                language,
                country,
            ),
            credits,
            {"summary": overview},
        )
        if i in (1, 2, 3):
            db.execute(
                "INSERT INTO awards VALUES(?,?,?,?,?,?)",
                (imdb, "Fixture", "Picture", year, title, int(i == 1)),
            )
    db.commit()
