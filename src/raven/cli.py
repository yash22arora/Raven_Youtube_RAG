"""`raven` command line. Phase 1 adds `ingest`, Phase 2 adds `ask`."""

import typer
from sqlalchemy import text

from raven import __version__
from raven.db import get_engine

app = typer.Typer(help="Raven: grounded RAG over finance YouTube channels", no_args_is_help=True)


@app.command()
def version() -> None:
    """Print the Raven version."""
    typer.echo(__version__)


@app.command()
def doctor() -> None:
    """Check the database is reachable, migrated, and has pgvector."""
    with get_engine().connect() as conn:
        conn.execute(text("SELECT 1"))
        has_vector = conn.execute(
            text("SELECT count(*) FROM pg_extension WHERE extname = 'vector'")
        ).scalar_one()
        revision = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    typer.echo("database: reachable")
    typer.echo(f"pgvector: {'installed' if has_vector else 'MISSING (run make migrate)'}")
    typer.echo(f"migration: {revision or 'none (run make migrate)'}")


if __name__ == "__main__":
    app()
