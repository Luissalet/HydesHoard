"""Local transports with separate credentials and no service autostart."""

from dataclasses import dataclass
from ipaddress import ip_address
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from .errors import DomainError
from .hoard_link._hubclient import hub_url
from .models import Audience

SCOPE = {"owner": "persona.owner.read", "third_party": "persona.third_party.read"}


def local_url(value: str) -> str:
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        if (parsed.scheme == "http" and host and parsed.port and not parsed.username and not parsed.password
                and parsed.path in ("", "/") and not parsed.query and not parsed.fragment
                and (host == "localhost" or ip_address(host).is_loopback)):
            return value.rstrip("/")
    except (TypeError, ValueError):
        pass
    raise ValueError("a loopback HTTP origin with an explicit port is required")


@dataclass(frozen=True)
class DorianTools:
    credential_file: Path | None
    transport: httpx.BaseTransport | None = None

    def call(self, tool: str, audience: Audience, **arguments) -> dict:
        if self.credential_file is None:
            raise DomainError("persona_unconfigured", 503)
        try:
            credential = json.loads(self.credential_file.read_text(encoding="utf-8-sig"))
            root = local_url(credential["url"])
            token = credential["token"]
            if not isinstance(token, str) or not token or not token.isascii() or any(ord(c) < 33 for c in token):
                raise ValueError("invalid credential")
        except (OSError, ValueError, TypeError, KeyError):
            raise DomainError("persona_unconfigured", 503) from None
        if urlsplit(root).port == 8741:
            raise DomainError("persona_denied", 403)
        with httpx.Client(timeout=10, trust_env=False, follow_redirects=False, transport=self.transport) as client:
            def invoke(name: str, request: dict) -> dict:
                try:
                    result = client.post(root + "/agent/call", headers={"Authorization": f"Bearer {token}"},
                                         json={"tool": name, "arguments": request})
                    if result.status_code in (401, 403):
                        raise DomainError("persona_denied", 403)
                    result.raise_for_status()
                    data = result.json()
                    if not isinstance(data, dict):
                        raise ValueError("invalid response")
                    return data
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

    def draft(self, messages: list[dict], schema: dict, *, timeout_s: float = 38,
              max_tokens: int = 450, effort: str | None = None) -> dict:
        try:
            url = local_url(self.base_url)
            token = self.token_file.read_text(encoding="utf-8-sig").strip() if self.token_file else ""
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            body = {
                "capability": "llm", "messages": messages, "json": schema,
                "timeout_s": timeout_s, "max_tokens": max_tokens,
            }
            if effort is not None:
                body["effort"] = effort
            with httpx.Client(timeout=timeout_s + 7, trust_env=False, follow_redirects=False, transport=self.transport) as client:
                response = client.post(url + "/api/link/chat", headers=headers, json=body)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or data.get("ok") is not True:
                raise ValueError("model failed")
            draft = data.get("json")
            if not isinstance(draft, dict):
                raise ValueError("model did not return a structured answer")
            return draft
        except (httpx.HTTPError, OSError, ValueError, TypeError):
            raise DomainError("model_unavailable", 503) from None


def production_clients() -> tuple[DorianTools, HubModel]:
    credential = os.environ.get("HYDE_DORIAN_CREDENTIAL_FILE")
    hub_token = os.environ.get("HOARD_HUB_TOKEN_FILE")
    return DorianTools(Path(credential) if credential else None), HubModel(
        hub_url(), Path(hub_token) if hub_token else None,
    )
