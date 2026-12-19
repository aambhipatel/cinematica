"""Start the internal Compose service without writing synthetic data to user catalogs."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

from cineagent.db.store import connect
from scripts.seed_sample import seed


def prepare_catalog():
    configured = os.getenv("CINE_DB")
    if configured:
        return Path(configured)
    for path in (Path("data/real.db"), Path("data/sample.db")):
        if path.is_file():
            return path

    # A new bind mount can be root-owned. Seed in a writable Docker volume
    # and publish only after the SQLite connection has committed and closed.
    sample = Path("fallback/sample.db")
    if not sample.exists():
        sample.parent.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=sample.parent) as temp:
            staging = Path(temp) / "sample.db"
            with connect(staging) as db:
                seed(db, 2000)
            staging.replace(sample)
    return sample


if __name__ == "__main__":
    os.environ["CINE_DB"] = str(prepare_catalog())
    uvicorn.run(
        "cineagent.channels.http:app",
        host="0.0.0.0",
        port=8001,
        access_log=False,
        timeout_graceful_shutdown=10,
    )
