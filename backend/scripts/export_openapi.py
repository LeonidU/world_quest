"""Write the OpenAPI schema to a file (default: ../frontend/openapi.json).

The frontend generates its TypeScript API types from this file, so the
contract is defined once, in the FastAPI code.
"""

import json
import sys
from pathlib import Path

from app.main import app

DEFAULT_OUT = Path(__file__).resolve().parents[2] / "frontend" / "openapi.json"


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUT
    out.write_text(json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n")
    print(f"OpenAPI schema written to {out}")


if __name__ == "__main__":
    main()
