"""Bounded catalog API calls. Only send title names or supported metadata filters."""

import hashlib
import os
import re
import time
from threading import Lock

import httpx

from cineagent.db.catalog import tmdb_record
from cineagent.db.query_builder import search
from cineagent.orchestrator.trace import step

TMDB = "https://api.themoviedb.org/3/"
OMDB = "https://www.omdbapi.com/"
_gate = Lock()
_next = {}


def get(client, url, params, deadline):
    """Space calls across sessions and stop on quota errors without blocking chat."""
    tmdb = url.startswith(TMDB)
    key = os.getenv("TMDB_API_KEY" if tmdb else "OMDB_API_KEY")
    if not key:
        return {}
    host = "TMDB" if tmdb else "OMDb"
    with _gate:
        start = max(time.monotonic(), _next.get(host, 0))
        if start + 0.25 >= deadline:
            return {}
        _next[host] = start + (0.26 if tmdb else 1.1)
    time.sleep(max(0, start - time.monotonic()))
    step(host + " / catalog lookup")
    params = dict(params)
    params["api_key" if tmdb else "apikey"] = key
    try:
        response = client.get(
            url, params=params, timeout=min(3, max(0.1, deadline - time.monotonic()))
        )
        if response.status_code == 429:
            retry = response.headers.get("Retry-After", "")
            seconds = int(retry) if retry.isdigit() else 60
            with _gate:
                _next[host] = time.monotonic() + max(1, seconds)
        response.raise_for_status()
        data = response.json()
        if isinstance(data, dict):
            return data
    except (httpx.HTTPError, ValueError):
        # HTTP errors include the URL and credentials. Never print them.
        step(host + " / unavailable")
    return {}


def omdb_record(data):
    """Keep OMDb-only people in a separate ID range from TMDB's positive IDs."""
    kind = {"series": "tv", "movie": "movie"}[data["Type"]]
    imdb = data["imdbID"]
    if not re.fullmatch(r"tt\d{7,10}", imdb):
        raise ValueError("Invalid IMDb ID")
    people = []
    for field, role in (("Director", "director"), ("Actors", "cast")):
        for name in data.get(field, "").split(", "):
            if name and name != "N/A":
                digest = hashlib.sha256(name.casefold().encode()).digest()
                people.append((-int.from_bytes(digest[:7]), name, role))

    def number(field, convert=int):
        value = data.get(field)
        if value and value != "N/A":
            return convert(value.split()[0].replace(",", ""))
        return None

    genres = data.get("Genre", "").lower().replace("sci-fi", "science fiction")
    overview = data.get("Plot", "")
    year = data.get("Year", "")[:4]
    fields = (
        imdb,
        None,
        kind,
        data["Title"],
        int(year) if year.isdigit() else None,
        number("Runtime"),
        genres.replace(", ", ","),
        overview,
        number("imdbRating", float),
        number("imdbVotes"),
        None,
        None,
        None,
    )
    return fields, people, {"OMDb": overview}


def discover(db, client, kind, f, deadline):
    """Translate only constraints supported by discovery. SQLite verifies the rest."""
    params = {}
    date = "primary_release_date" if kind == "movie" else "first_air_date"
    for key, value in (
        (date + ".gte", str(f.year_min) + "-01-01" if f.year_min else None),
        (date + ".lte", str(f.year_max) + "-12-31" if f.year_max else None),
        ("with_original_language", f.language),
        ("with_origin_country", f.country),
        ("vote_average.gte", f.min_rating),
        ("with_runtime.gte", f.runtime_min),
        ("with_runtime.lte", f.runtime_max),
    ):
        if value is not None:
            params[key] = value
    if f.director or f.people:
        if kind != "movie":
            return []
        ids = []
        for name in ([f.director] if f.director else []) + (f.people or []):
            found = db.execute(
                "SELECT id FROM people WHERE name=? AND id>0 LIMIT 2", (name,)
            ).fetchall()
            if len(found) == 1:
                ids.append(str(found[0][0]))
                continue
            persons = get(client, TMDB + "search/person", {"query": name}, deadline)
            matches = [
                str(int(p["id"]))
                for p in persons.get("results", [])
                if p["name"].casefold() == name.casefold()
            ]
            if len(matches) != 1:
                return []
            ids.extend(matches)
        params["with_people"] = ",".join(ids)
    if f.genres:
        data = get(client, TMDB + "genre/" + kind + "/list", {}, deadline)
        genres = {g["name"].lower(): str(g["id"]) for g in data.get("genres", [])}
        if not all(g.lower() in genres for g in f.genres):
            return []
        params["with_genres"] = ",".join(genres[g.lower()] for g in f.genres)
    if not params or f.award:
        return []
    return get(client, TMDB + "discover/" + kind, params, deadline).get("results", [])


def candidates(db, client, f, deadline):
    if f.title:
        route = f.type or "multi"
        params = {"query": f.title}
        if f.year_min and f.year_min == f.year_max and f.type:
            params["year" if f.type == "movie" else "first_air_date_year"] = f.year_min
        items = get(client, TMDB + "search/" + route, params, deadline).get(
            "results", []
        )
        for item in items:
            kind = item.get("media_type", f.type)
            name = item.get("title") or item.get("name") or ""
            if kind in ("movie", "tv") and name.casefold() == f.title.casefold():
                date = item.get("release_date") or item.get("first_air_date") or ""
                if (
                    date
                    and f.year_min == f.year_max
                    and f.year_min
                    and date[:4] != str(f.year_min)
                ):
                    continue
                yield kind, item
    else:
        for kind in ([f.type] if f.type else ["movie", "tv"]):
            for item in discover(db, client, kind, f, deadline):
                yield kind, item


def records(db, client, f, deadline, limit):
    """Bound detail fan-out even if the search provider returns many bad records."""
    attempted = 0
    if os.getenv("TMDB_API_KEY"):
        for kind, item in candidates(db, client, f, deadline):
            if item.get("adult") or not isinstance(item.get("id"), int):
                continue
            if db.execute(
                "SELECT 1 FROM titles WHERE type=? AND tmdb_id=?", (kind, item["id"])
            ).fetchone():
                continue
            attempted += 1
            data = get(
                client,
                TMDB + kind + "/" + str(item["id"]),
                {"append_to_response": "external_ids,credits,reviews"},
                deadline,
            )
            if data.get("id") == item["id"] and not data.get("adult"):
                try:
                    yield tmdb_record(kind, data, {})
                except (KeyError, AttributeError, TypeError, ValueError):
                    step("TMDB / incomplete record skipped")
            if attempted >= limit or time.monotonic() >= deadline:
                break
    if (
        f.title
        and os.getenv("OMDB_API_KEY")
        and time.monotonic() < deadline
        and not search(db, f)
    ):
        params = {"t": f.title, "plot": "full"}
        if f.type:
            params["type"] = "series" if f.type == "tv" else "movie"
        if f.year_min and f.year_min == f.year_max:
            params["y"] = f.year_min
        data = get(client, OMDB, params, deadline)
        if data.get("Response") == "True":
            yield omdb_record(data)
