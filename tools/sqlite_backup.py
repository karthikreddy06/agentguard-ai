"""Create an owner-only, consistent SQLite copy without replacing any file."""

import argparse
from contextlib import closing
import os
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile


def backup(source: Path, target: Path) -> None:
    try:
        with NamedTemporaryFile(dir=target.parent, prefix=".agentguard-backup-", delete=False) as handle:
            scratch = Path(handle.name)
            os.fchmod(handle.fileno(), 0o600)
    except OSError:
        raise SystemExit("Cannot create a backup in the destination directory.") from None
    try:
        uri = f"{source.resolve(strict=True).as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as original, closing(sqlite3.connect(scratch)) as copy:
            original.backup(copy)
            if copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise sqlite3.DatabaseError
        os.link(scratch, target)
    except FileExistsError:
        raise SystemExit("The destination exists. Select a new path.") from None
    except (OSError, sqlite3.Error):
        raise SystemExit("Backup failed. Check the source, permissions, and available storage.") from None
    finally:
        scratch.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    backup(args.source, args.destination)
    print("Consistent owner-only SQLite copy created.")
