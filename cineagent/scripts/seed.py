"""Run with python -m scripts.seed. Cache keys exclude credentials."""

import argparse
import csv
import hashlib
import json
import os
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

from cineagent.db.store import connect, initialize, insert_title

TMDB = "https://api.themoviedb.org/3/"
CACHE = Path("data/cache")
last = {}


def fetch(client, url, params, interval):
    public = {k: v for k, v in params.items() if k not in ("api_key", "apikey")}
    key = hashlib.sha256(
        (url + json.dumps(public, sort_keys=True)).encode()
    ).hexdigest()
    path = CACHE / (key + ".json")
    if path.exists():
        return json.loads(path.read_bytes())
    CACHE.mkdir(exist_ok=True, parents=True)
    host = httpx.URL(url).host
    for attempt in range(4):
        time.sleep(max(0, last.get(host, 0) + interval - time.monotonic()))
        last[host] = time.monotonic()
        try:
            response = client.get(url, params=params)
            if response.status_code == 429 or response.status_code >= 500:
                time.sleep(
                    max(2**attempt, float(response.headers.get("Retry-After", "0")))
                )
                continue
            if response.status_code == 404:
                return {}
            if response.status_code != 200:
                raise RuntimeError(
                    "HTTP " + str(response.status_code) + " from " + host
                )
            data = response.json()
            if "limit" in data.get("Error", "").lower():
                raise RuntimeError("Daily quota reached. Resume later.")
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(response.content)
            tmp.replace(path)
            return data
        except (httpx.TransportError, ValueError):
            time.sleep(2**attempt)
    raise RuntimeError("Request failed for " + host + " after retries")


def movie(db, kind, d, omdb):
    date = d.get("release_date") or d.get("first_air_date")
    countries = d.get("production_countries") or []
    country = countries[0]["iso_3166_1"] if countries else None
    genres = ",".join(g["name"].lower() for g in d["genres"])
    credits = d.get("credits", {})
    people = [(p["id"], p["name"], "cast") for p in credits.get("cast", [])[:35]]
    people.extend(
        (p["id"], p["name"], "director" if p["job"] == "Director" else "crew")
        for p in credits.get("crew", [])
    )
    overview = d.get("overview") or ""
    reviews = {"TMDB": overview}
    if omdb.get("Plot") not in (None, "N/A"):
        reviews["OMDb"] = omdb["Plot"]
    for r in d.get("reviews", {}).get("results", [])[:3]:
        reviews["TMDB review " + r["id"]] = r["content"][:1500]
    runtime = d.get("runtime") or (d.get("episode_run_time") or [None])[0]
    return insert_title(
        db,
        (
            d["external_ids"].get("imdb_id") or None,
            d["id"],
            kind,
            d.get("title") or d.get("name"),
            int(date[:4]) if date else None,
            runtime,
            genres,
            overview,
            d["vote_average"],
            d["vote_count"],
            d["popularity"],
            d["original_language"],
            country,
        ),
        people,
        reviews,
    )


def catalog(db, client, pages, budget):
    key = os.getenv("TMDB_API_KEY")
    if not key:
        raise RuntimeError("Set TMDB_API_KEY or pass --pages 0 for awards only")

    def tmdb(route, **params):
        return fetch(client, TMDB + route, dict(params, api_key=key), 0.25)

    for page in range(1, pages + 1):
        for kind in ("movie", "tv"):
            results = tmdb("discover/" + kind, page=page, sort_by="popularity.desc")
            for item in results.get("results", []):
                if db.execute(
                    "SELECT 1 FROM titles WHERE type=? AND tmdb_id=?",
                    (kind, item["id"]),
                ).fetchone():
                    continue
                data = tmdb(
                    kind + "/" + str(item["id"]),
                    append_to_response="external_ids,credits,reviews",
                )
                if not data:
                    continue
                imdb = data["external_ids"].get("imdb_id")
                omdb = {}
                if imdb and budget and os.getenv("OMDB_API_KEY"):
                    omdb = fetch(
                        client,
                        "https://www.omdbapi.com/",
                        {
                            "i": imdb,
                            "apikey": os.environ["OMDB_API_KEY"],
                            "plot": "short",
                        },
                        1.1,
                    )
                    budget -= 1
                movie(db, kind, data, omdb)
                db.commit()
            print("Completed", kind, page, flush=True)


SPARQL = """
SELECT DISTINCT ?imdb_id ?category ?year ?nominee ?won WHERE {
  ?award rdfs:label ?category .
  FILTER(LANG(?category)="en" && STRSTARTS(STR(?category),"Academy Award for "))
  VALUES (?rel ?won) { (p:P1411 0) (p:P166 1) }
  ?subject ?rel ?statement .
  ?statement (ps:P1411|ps:P166) ?award ; pq:P585 ?date .
  BIND(YEAR(?date) AS ?year)
  OPTIONAL { ?statement pq:P1686 ?work }
  BIND(COALESCE(?work,?subject) AS ?film)
  ?film wdt:P345 ?imdb_id .
  FILTER(STRSTARTS(?imdb_id,"tt"))
  ?subject rdfs:label ?nominee . FILTER(LANG(?nominee)="en")
} ORDER BY ?year ?imdb_id ?category ?nominee ?won LIMIT 1000 OFFSET """


def nominations(client, path):
    if path.exists():
        with path.open(encoding="utf-8-sig") as file:
            yield from csv.DictReader(file)
        return
    offset = 0
    while True:
        result = fetch(
            client,
            "https://query.wikidata.org/sparql",
            {"format": "json", "query": SPARQL + str(offset)},
            2,
        )
        rows = result["results"]["bindings"]
        for row in rows:
            yield {k: v["value"] for k, v in row.items()}
        if len(rows) < 1000:
            break
        offset += 1000


def awards(db, rows):
    for row in rows:
        won = str(row["won"]).lower() in {"1", "true", "yes", "winner"}
        db.execute(
            """INSERT INTO awards VALUES(?,?,?,?,?,?)
        ON CONFLICT DO UPDATE SET won=max(awards.won,excluded.won)""",
            (
                row.get("imdb_id") or "",
                row.get("ceremony") or "Academy Awards",
                row["category"],
                int(row["year"][:4]),
                row["nominee"],
                int(won),
            ),
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="data/real.db")
    parser.add_argument("--env", default=".env")
    parser.add_argument(
        "--pages", type=int, default=35, choices=range(501), metavar="0..500"
    )
    parser.add_argument("--omdb-budget", type=int, default=50)
    parser.add_argument("--awards", type=Path, default=Path("data/awards.csv"))
    args = parser.parse_args()
    load_dotenv(args.env)
    with (
        connect(args.db) as db,
        httpx.Client(
            timeout=75,
            headers={
                "User-Agent": "CineAgent/0.1 (film catalog portfolio; local research)"
            },
        ) as client,
    ):
        initialize(db, "real")
        db.commit()
        if args.pages:
            catalog(db, client, args.pages, max(0, args.omdb_budget))
        awards(db, nominations(client, args.awards))
        for table in ("titles", "people", "credits", "awards", "reviews_corpus"):
            print(table, db.execute("SELECT count(*) FROM " + table).fetchone()[0])


if __name__ == "__main__":
    main()
