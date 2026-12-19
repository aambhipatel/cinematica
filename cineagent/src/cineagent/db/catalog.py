"""Shared field mapping for bulk imports and on-demand retrieval."""


def tmdb_record(kind, d, omdb):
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
    return (
        (
            (d.get("external_ids") or {}).get("imdb_id") or d.get("imdb_id") or None,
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
