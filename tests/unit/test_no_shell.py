"""Nothing in Raven runs a shell or a subprocess (L5 threat model: a job must never be able to
make the home machine run a command). yt-dlp and pyannote are used as libraries; ffmpeg is only
called by yt-dlp's own post-processor with fixed arguments."""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "raven"
BANNED_MODULES = {"subprocess", "pty", "pexpect", "sh"}
BANNED_CALLS = {"system", "popen", "spawnl", "spawnv", "execv", "execl", "startfile"}


def test_no_shell_or_subprocess_anywhere_in_src():
    found = []
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found += [(path, a.name) for a in node.names if a.name in BANNED_MODULES]
            elif isinstance(node, ast.ImportFrom) and node.module in BANNED_MODULES:
                found.append((path, node.module))
            elif isinstance(node, ast.Attribute) and node.attr in BANNED_CALLS:
                if isinstance(node.value, ast.Name) and node.value.id == "os":
                    found.append((path, f"os.{node.attr}"))
            elif isinstance(node, ast.keyword) and node.arg == "shell":
                found.append((path, "shell="))
            elif isinstance(node, ast.Call) and getattr(node.func, "id", None) in ("eval", "exec"):
                found.append((path, node.func.id))
    assert not found, found
