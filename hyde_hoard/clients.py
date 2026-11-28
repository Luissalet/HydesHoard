"""Local transports with separate credentials and no service autostart."""

from contextlib import nullcontext
from dataclasses import dataclass
from ipaddress import ip_address
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import httpx

from .errors import DomainError
from .hoard_link._hubclient import hub_url
from .models import Audience

if TYPE_CHECKING:
    from .demo_setup import DemoSetup

SCOPE = {"owner": "persona.owner.read", "third_party": "persona.third_party.read"}


def local_url(value: str) -> str:
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        if (parsed.scheme == "http" and host and parsed.port and parsed.username is None and parsed.password is None
                and parsed.path in ("", "/") and not parsed.query and not parsed.fragment
                and (host == "localhost" or ip_address(host).is_loopback)):
            return value.rstrip("/")
    except (TypeError, ValueError):
        pass
    raise ValueError("a loopback HTTP origin with an explicit port is required")


def demo_origin(value: str) -> str:
    root = local_url(value)
    if urlsplit(root).port == 8741:
        raise ValueError("the personal archive port is forbidden")
    return root


def read_dorian_credential(path: Path | None) -> tuple[str, str]:
    if path is None:
        raise DomainError("persona_unconfigured", 503)
    try:
        credential = json.loads(path.read_text(encoding="utf-8-sig"))
        root = local_url(credential["url"])
        token = credential["token"]
        if not isinstance(token, str) or not token or not token.isascii() or any(ord(c) < 33 for c in token):
            raise ValueError("invalid credential")
    except (OSError, ValueError, TypeError, KeyError):
        raise DomainError("persona_unconfigured", 503) from None
    try:
        return demo_origin(root), token
    except ValueError:
        raise DomainError("persona_denied", 403) from None


def configured_dorian_credential() -> Path | None:
    path = os.environ.get("HYDE_DORIAN_CREDENTIAL_FILE")
    return Path(path).expanduser() if path else None


class DorianRejected(DomainError):
    """The archive rejected its bearer credential."""


@dataclass(frozen=True)
class DorianTools:
    credential_file: Path | None
    transport: httpx.BaseTransport | None = None
    setup: "DemoSetup | None" = None
    client: httpx.Client | None = None

    def call(self, tool: str, audience: Audience, **arguments) -> dict:
        if self.setup is not None:
            self.setup.before_turn()
        root, token = read_dorian_credential(self.credential_file)
        try:
            return self._call(root, token, tool, audience, arguments)
        except DorianRejected:
            if self.setup is None or not self.setup.replace_rejected(token):
                raise
        root, token = read_dorian_credential(self.credential_file)
        return self._call(root, token, tool, audience, arguments)

    def _call(self, root: str, token: str, tool: str, audience: Audience, arguments: dict) -> dict:
        headers = {"Authorization": f"Bearer {token}", "X-Hoard-Space": "demo"}
        timeout = httpx.Timeout(10, connect=2)
        session = nullcontext(self.client) if self.client is not None else httpx.Client(
            trust_env=False, follow_redirects=False, transport=self.transport,
        )
        with session as client:
            def invoke(name: str, request: dict) -> dict:
                try:
                    result = client.post(root + "/agent/call", headers=headers,
                                         json={"tool": name, "arguments": request}, timeout=timeout)
                    if result.status_code in (401, 403):
                        raise DorianRejected("persona_denied", 403)
                    result.raise_for_status()
                    data = result.json()
                    if not isinstance(data, dict):
                        raise ValueError("invalid response")
                    return data
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    code = "demo_archive_stopped" if self.setup else "persona_unavailable"
                    raise DomainError(code, 503) from None
                except (httpx.HTTPError, ValueError):
                    raise DomainError("persona_unavailable", 503) from None

            status = invoke("connection_status", {})
            scopes = status.get("scopes")
            if status.get("space") != "demo" or not isinstance(scopes, list) or SCOPE[audience] not in scopes:
                raise DomainError("persona_denied", 403)
            return invoke(tool, {"audience": audience, **arguments})


@dataclass(frozen=True)
class HubModel:
    base_url: str
    token_file: Path | None
    transport: httpx.BaseTransport | None = None
    client: httpx.Client | None = None

    def draft(self, messages: list[dict], schema: dict, *, timeout_s: float = 38,
              max_tokens: int = 450, effort: str | None = None) -> dict:
        try:
            url = local_url(self.base_url)
            origin = urlsplit(url)
            if origin.hostname == "localhost":
                url = f"http://127.0.0.1:{origin.port}"
            try:
                token = self.token_file.read_text(encoding="utf-8-sig").strip() if self.token_file else ""
            except OSError:
                raise DomainError("hub_authorization_required", 503) from None
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            body = {
                "capability": "llm", "messages": messages, "json": schema,
                "timeout_s": timeout_s, "max_tokens": max_tokens,
            }
            if effort is not None:
                body["effort"] = effort
            session = nullcontext(self.client) if self.client is not None else httpx.Client(
                trust_env=False, follow_redirects=False, transport=self.transport,
            )
            with session as client:
                response = client.post(url + "/api/link/chat", headers=headers, json=body, timeout=timeout_s + 7)
            if response.status_code == 401:
                raise DomainError("hub_authorization_required", 503)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or data.get("ok") is not True:
                raise ValueError("model failed")
            if data.get("completed") is False or data.get("finish_reason") in ("length", "max_tokens"):
                raise DomainError("invalid_reply", 502)
            draft = data.get("json")
            if not isinstance(draft, dict):
                raise DomainError("invalid_reply", 502)
            return draft
        except (httpx.HTTPError, ValueError, TypeError):
            raise DomainError("model_unavailable", 503) from None


def production_clients(data_dir: Path, *, demo_setup: "DemoSetup | None" = None,
                       client: httpx.Client | None = None) -> tuple[DorianTools, HubModel]:
    credential = demo_setup.external if demo_setup is not None else configured_dorian_credential()
    if demo_setup is None and credential is not None and not credential.is_file():
        credential = None
    app_token = os.environ.get("HYDE_TOKEN_FILE")
    token_file = Path(app_token).expanduser() if app_token else data_dir / "mcp-token"
    return (
        DorianTools(credential or data_dir / "dorian-credential.json", setup=None if credential else demo_setup,
                    client=client),
        HubModel(hub_url(), token_file, client=client),
    )
