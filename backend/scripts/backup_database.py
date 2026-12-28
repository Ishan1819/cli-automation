import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def backup_database(database: Path, backup_directory: Path) -> Path:
    if not database.exists():
        raise FileNotFoundError(f"Database not found: {database}")
    backup_directory.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    destination = backup_directory / f"{database.stem}-{timestamp}.db"

    source = sqlite3.connect(str(database), timeout=30)
    target = sqlite3.connect(str(destination), timeout=30)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Create a consistent SQLite backup")
    parser.add_argument(
        "--database",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "data" / "clinic.db",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "backups",
    )
    args = parser.parse_args()
    print(backup_database(args.database, args.output))
