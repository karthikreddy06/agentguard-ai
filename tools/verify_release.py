"""Check release artifacts and frozen research without provider access."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

from agentguard.benchmarks.dataset import Benchmark
from agentguard.benchmarks.routing_pilot import freeze_state
from dotenv import dotenv_values


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--working-tree", action="store_true", help="Also inspect proposed files and built assets.")
    args = parser.parse_args()
    git_args = ["git", "ls-files", "-z", "--cached"]
    if args.working_tree:
        git_args += ["--others", "--exclude-standard"]
    files = {Path(os.fsdecode(name)) for name in subprocess.check_output(git_args).split(b"\0") if name}
    compiled = {path for path in Path("frontend/dist").rglob("*") if path.is_file()} if args.working_tree else set()
    local = dotenv_values(".env", interpolate=False) if Path(".env").is_file() else {}
    secrets = {value.encode() for key, value in (local | os.environ).items()
               if key in {"GROQ_API_KEY"} and value}
    credentials = tuple(re.compile(pattern) for pattern in (
        rb"\bgsk_[A-Za-z0-9_-]{32,}", rb"github_pat_[A-Za-z0-9_]{30,}",
        rb"\bgh[pousr]_[A-Za-z0-9]{30,}", rb"-----BEGIN [A-Z ]*PRIVATE KEY-----",
        rb"\bAKIA[A-Z0-9]{16}\b",
    ))
    for path in sorted(files | compiled):
        if (not path.is_file() or path.is_symlink()
                or (path.name.startswith(".env") and path.name != ".env.example")
                or path.suffix in {".sqlite", ".sqlite3", ".db", ".pyc", ".zip"}
                or set(path.parts) & {".agentguard", ".venv", "node_modules", "__pycache__"}):
            raise SystemExit(f"Disallowed release path: {path}")
        data = path.read_bytes()
        if (data.startswith(b"SQLite format 3\x00") or any(secret in data for secret in secrets)
                or any(pattern.search(data) for pattern in credentials)):
            raise SystemExit(f"Private data or credential pattern in: {path}")
    for line in Path("reports/evidence.sha256").read_text().splitlines():
        digest, name = line.split("  ", 1)
        if hashlib.sha256(Path(name).read_bytes()).hexdigest() != digest:
            raise SystemExit(f"Evidence checksum mismatch: {name}")
    benchmark = Benchmark()
    benchmark.verify_references()
    if freeze_state() != json.loads(Path("reports/phase3-policy-freeze.json").read_text())["sha256"]:
        raise SystemExit("Frozen Phase 3 policy files differ.")
    print(f"Verified {len(files)} repository files, {len(compiled)} compiled assets, dataset and frozen evidence.")


if __name__ == "__main__":
    main()
