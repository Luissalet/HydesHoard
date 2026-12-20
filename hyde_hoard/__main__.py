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
from .draft_trace import CAPTURE_ENV, isolated_capture_dir
from .voice import Voice


def main() -> int:
    parser = argparse.ArgumentParser(description="Start the local digital double.")
    parser.add_argument("--port", type=int)
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--isolated-qa", action="store_true", help="Allow explicit draft capture in an isolated QA run.")
    parser.add_argument("--no-browser", action="store_true", help="Compatible launch option. The server runs on loopback.")
    args = parser.parse_args()
    capture = None
    if args.isolated_qa and (output := os.environ.get(CAPTURE_ENV)):
        try:
            capture = isolated_capture_dir(output, args.data_dir, args.port)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    port = args.port if args.port is not None else int(os.environ.get("HYDE_PORT", str(DEFAULT_PORT)))
    data_dir = args.data_dir if args.data_dir is not None else Path(os.environ.get(
        "HYDE_DATA_DIR", str(Path(__file__).resolve().parent.parent / "data"),
    ))
    demo_setup = DemoSetup.from_env(data_dir)
    configured_token = os.environ.get("HYDE_TOKEN_FILE")
    with httpx.Client(trust_env=False, follow_redirects=False) as client:
        dorian, model = production_clients(data_dir, demo_setup=demo_setup, client=client)
        app = create_app(data_dir, port=port, dorian=dorian, model=model,
                         token_file=Path(configured_token) if configured_token else None,
                         voice=Voice.from_env(data_dir), demo_setup=demo_setup, draft_capture_dir=capture)
        try:
            app.state.studio.learning.start()
            uvicorn.run(app, host="127.0.0.1", port=port)
        finally:
            app.state.studio.learning.close()
            if app.state.avatar_engine is not None:
                app.state.avatar_engine.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
