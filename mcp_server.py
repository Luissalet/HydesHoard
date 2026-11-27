"""Stdio bridge for a running local instance."""

from pathlib import Path

from hyde_hoard import APP_ID, DEFAULT_PORT, SERVICE, display_name
from hyde_hoard.hoard_link.bridge import CatalogBridge


class DisplayNameBridge(CatalogBridge):
    def build_server(self):
        server = super().build_server()
        server._mcp_server.name = self.title
        return server


if __name__ == "__main__":
    DisplayNameBridge(
        app=APP_ID, service=SERVICE, package="hyde_hoard", default_port=DEFAULT_PORT,
        data_dir_env="HYDE_DATA_DIR", title=display_name(), root=Path(__file__),
        autostart=False, default_timeout=150,
    ).run_bridge()
