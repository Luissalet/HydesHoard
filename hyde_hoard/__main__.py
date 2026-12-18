"""Start only this loopback application."""

import argparse
import os
from pathlib import Path

import httpx
import uvicorn

from . import DEFAULT_PORT
from .api import create_app
from .clients import production_clients
from .demo_setup import DemoSetup
from .voice import Voice


def main() -> int:
    parser = argparse.ArgumentParser(description="Start the local digital double.")
    parser.add_argument("--port", type=int, default=int(os.environ.get("HYDE_PORT", str(DEFAULT_PORT))))
    parser.add_argument("--data-dir", type=Path, default=Path(os.environ.get(
        "HYDE_DATA_DIR", str(Path(__file__).resolve().parent.parent / "data"),
    )))
    parser.add_argument("--no-browser", action="store_true", help="Compatible launch option. The server runs on loopback.")
    args = parser.parse_args()
    demo_setup = DemoSetup.from_env(args.data_dir)
    configured_token = os.environ.get("HYDE_TOKEN_FILE")
    with httpx.Client(trust_env=False, follow_redirects=False) as client:
        dorian, model = production_clients(args.data_dir, demo_setup=demo_setup, client=client)
        app = create_app(args.data_dir, port=args.port, dorian=dorian, model=model,
                         token_file=Path(configured_token) if configured_token else None,
                         voice=Voice.from_env(args.data_dir), demo_setup=demo_setup)
        try:
            app.state.studio.learning.start()
            uvicorn.run(app, host="127.0.0.1", port=args.port)
        finally:
            app.state.studio.learning.close()
            if app.state.avatar_engine is not None:
                app.state.avatar_engine.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
