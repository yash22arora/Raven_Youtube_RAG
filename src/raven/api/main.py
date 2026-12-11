"""HTTP API. Phase 0 has only /health; /ask arrives in Phase 2."""

from typing import Annotated

from fastapi import Depends, FastAPI
from sqlalchemy.orm import Session

from raven import __version__
from raven.db import get_session, ping

app = FastAPI(title="Raven", version=__version__)

SessionDep = Annotated[Session, Depends(get_session)]


@app.get("/health")
def health(session: SessionDep) -> dict:
    return {"status": "ok", "db": ping(session), "version": __version__}
