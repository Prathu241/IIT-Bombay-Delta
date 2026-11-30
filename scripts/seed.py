"""Seed the deployed scholarship catalog without Python dependencies."""
import json
from pathlib import Path
import subprocess
import sys


def attribute(value):
    if value is None:
        return {"NULL": True}
    if isinstance(value, bool):
        return {"BOOL": value}
    if isinstance(value, str):
        return {"S": value}
    if isinstance(value, (int, float)):
        return {"N": str(value)}
    if isinstance(value, list):
        return {"L": [attribute(item) for item in value]}
    return {"M": {key: attribute(item) for key, item in value.items()}}


def main():
    table = sys.argv[1]
    aws = sys.argv[2] if len(sys.argv) > 2 else "aws"
    source = Path(__file__).resolve().parents[1] / "data" / "schemes.json"
    schemes = json.loads(source.read_text(encoding="utf-8"))
    puts = [{"PutRequest": {"Item": attribute(scheme)["M"]}} for scheme in schemes]
    result = subprocess.run([aws, "dynamodb", "batch-write-item", "--region", "ap-south-1",
                             "--request-items", json.dumps({table: puts}), "--output", "json",
                             "--no-cli-pager"], check=True, capture_output=True, text=True)
    if json.loads(result.stdout)["UnprocessedItems"]:
        raise SystemExit("Some scheme entries failed to write. Retry the seed.")
    print(f"Seeded {len(schemes)} official scholarship entries.")


if __name__ == "__main__":
    main()
