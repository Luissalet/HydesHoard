"""Local written-double application."""

import json
import sysconfig
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

APP_ID = "hyde"
SERVICE = APP_ID
DEFAULT_PORT = 5254
__version__ = "0.1.0"


def manifest_path() -> Path:
    project = Path(__file__).resolve().parent.parent / "faustus-plugin.json"
    if project.is_file():
        return project
    share = Path("share") / APP_ID / project.name
    try:
        package = distribution("hyde-hoard")
    except PackageNotFoundError:
        package = None
    for item in package.files or () if package else ():
        if str(item).replace("\\", "/").endswith(share.as_posix()):
            return Path(package.locate_file(item))
    return Path(sysconfig.get_path("data")) / share


def display_name() -> str:
    return json.loads(manifest_path().read_text(encoding="utf-8"))["name"]
