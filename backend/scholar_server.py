"""Run only the public catalog, without loading credentials or paid providers."""

from pathlib import Path

import uvicorn
from fastapi import FastAPI

from abundance_research.scholar import scholar_router

app = FastAPI(title="Abundance Scholar")
app.include_router(scholar_router(Path(__file__).parent / "data"))


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000, access_log=False)
