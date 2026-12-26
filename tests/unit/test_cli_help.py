import pytest
from typer.testing import CliRunner

from raven.cli import app

COMMANDS = [
    [],
    ["channels"],
    ["channels", "add"],
    ["channels", "list"],
    ["channels", "disable"],
    ["ingest"],
    ["ingest", "discover"],
    ["ingest", "transcripts"],
    ["ingest", "chunk"],
    ["ingest", "chapters"],
    ["ingest", "stats"],
    ["ingest", "export-transcripts"],
    ["chunks"],
    ["chunks", "show"],
    ["speakers"],
    ["speakers", "fetch-audio"],
    ["speakers", "diarize"],
    ["speakers", "show"],
    ["speakers", "name"],
    ["speakers", "exchanges"],
    ["speakers", "profiles"],
    ["speakers", "rebuild-profiles"],
    ["speakers", "eval-questions"],
    ["speakers", "export-turns"],
    ["speakers", "eval-naming"],
    ["speakers", "auto-name"],
    ["bench"],
    ["bench", "chunkers"],
    ["bench", "diarization"],
    ["bench", "exchanges"],
]


@pytest.mark.parametrize("command", COMMANDS, ids=lambda c: " ".join(c) or "raven")
def test_help_exits_zero(command: list[str]) -> None:
    result = CliRunner().invoke(app, [*command, "--help"])
    assert result.exit_code == 0, result.output
