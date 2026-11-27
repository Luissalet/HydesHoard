"""Start only this loopback application."""

import argparse
import os
from pathlib import Path

import uvicorn

from . import DEFAULT_PORT
from .api import create_app
from .clients import production_clients


def main() -> int:
    parser = argparse.ArgumentParser(description="Start the local written double.")
    parser.add_argument("--port", type=int, default=int(os.environ.get("SOSIA_PORT", str(DEFAULT_PORT))))
    parser.add_argument("--data-dir", type=Path, default=Path(os.environ.get(
        "SOSIA_DATA_DIR", str(Path(__file__).resolve().parent.parent / "data"),
    )))
    parser.add_argument("--no-browser", action="store_true", help="Compatible launch option. The server runs on loopback.")
    args = parser.parse_args()
    dorian, model = production_clients()
    configured_token = os.environ.get("SOSIA_TOKEN_FILE")
    app = create_app(args.data_dir, port=args.port, dorian=dorian, model=model,
                     token_file=Path(configured_token) if configured_token else None)
    uvicorn.run(app, host="127.0.0.1", port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
