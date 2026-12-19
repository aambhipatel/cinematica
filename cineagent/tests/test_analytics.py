import pandas as pd
import pytest

from cineagent.agents.analytics import Analytics
from cineagent.memory.session import Session


def test_pandas_baselines(db):
    t = pd.read_sql("SELECT * FROM titles", db)
    t["decade"] = t.year // 10 * 10
    t["genre"] = t.genres.str.split(",")
    c = pd.read_sql("SELECT * FROM credits", db)
    p = pd.read_sql("SELECT * FROM people", db)
    a = pd.read_sql("SELECT * FROM awards", db)
    directors = t.merge(
        c[c.role == "director"], left_on="id", right_on="title_id"
    ).merge(p, left_on="person_id", right_on="id")
    means = directors.groupby("name").rating.agg(["mean", "size"])
    for message, expected, keys in [
        ("runtime trends", t.groupby("decade").runtime.mean(), ["decade"]),
        (
            "average rating by genre and decade",
            t.explode("genre").groupby(["genre", "decade"]).rating.mean(),
            ["genre", "decade"],
        ),
        ("average rating by decade", t.groupby("decade").rating.mean(), ["decade"]),
        (
            "award win rates by category",
            a.groupby("category").won.mean() * 100,
            ["category"],
        ),
        (
            "top directors with at least 4 titles",
            means[means["size"] >= 4]["mean"],
            ["name"],
        ),
    ]:
        result = Analytics(db).handle(message, Session("a"))
        assert len(result.data["rows"]) == min(50, len(expected))
        for row in result.data["rows"]:
            key = tuple(row[k] for k in keys)
            assert row["value"] == pytest.approx(
                expected.loc[key if len(keys) > 1 else key[0]]
            )
            assert f"{row['value']:.2f}" in result.text


def test_rating_query_handles_all_null_group(db):
    db.execute(
        "INSERT INTO titles(id,imdb_id,tmdb_id,type,title,year,runtime,genres,overview,rating,vote_count,popularity,language,country) "
        "VALUES(99999,'tt9999999',99999,'movie','Null Rated',1920,90,'silent','x',NULL,0,1.0,'en','US')"
    )
    db.execute("INSERT INTO title_genres(title_id,genre) VALUES(99999,'silent')")
    db.commit()
    result = Analytics(db).handle("average rating by genre and decade", Session("a"))
    assert all(row["value"] is not None for row in result.data["rows"])
    assert not any(row.get("genre") == "silent" for row in result.data["rows"])
