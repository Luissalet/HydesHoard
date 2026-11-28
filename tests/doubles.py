"""Synthetic, in-memory authorities for checks."""

from copy import deepcopy
from hashlib import sha256
import json

from hyde_hoard.errors import DomainError


def sheet(audience="owner", version=1, phrase="Por partes."):
    value = {
        "schema_version": 1,
        "audience": audience,
        "status": "active",
        "disclose_digital_double": audience == "third_party",
        "provenance": {"archive": "demo", "producer": "dorian", "extractor": "verified-excerpts-v1"},
        "traits": [{
            "id": "demo-card-" + audience,
            "kind": "verbal_style",
            "feature": "rhythm",
            "context": "general",
            "frequency": "sometimes",
            "confidence": "moderate",
            "examples": [{"source_id": "demo-source-" + audience, "text": phrase}],
            "evidence": [{
                "source_id": "demo-source-" + audience,
                "card_id": "demo-card-" + audience,
                "origin": "owner_text",
            }],
        }],
        "version": version,
    }
    value["fingerprint"] = sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return value


class DorianDouble:
    def __init__(self):
        self.sheets = {audience: sheet(audience) for audience in ("owner", "third_party")}
        self.denied = set()
        self.calls = []
        self.memories = {
            ("owner", "canal"): [{"kind": "owner_statement", "claim_id": "demo-canal-1",
                                   "source_id": "demo-mem-1", "quote": "La compuerta se abrió al amanecer."}],
            ("third_party", "canal"): [{"kind": "reviewed_memory", "card_id": "demo-public-1",
                                         "source_id": "demo-mem-public", "quote": "El canal estaba en calma."}],
        }

    def call(self, tool, audience, **arguments):
        self.calls.append((tool, audience, arguments))
        if audience in self.denied:
            raise DomainError("persona_denied", 403)
        if tool == "read_persona_sheet":
            return deepcopy(self.sheets[audience])
        if tool == "recall_persona_memory":
            values = self.memories.get((audience, arguments["query"]), [])
            return {"status": "evidence" if values else "unknown", "evidence": deepcopy(values)}
        raise AssertionError(tool)


class ModelDouble:
    def __init__(self):
        self.calls = []
        self.behavior = None
        self.classifications = []
        self.classify_behavior = None
        self.fact_checks = []
        self.fact_behavior = None
        self.reviews = []
        self.review_behavior = None

    def draft(self, messages, schema, **options):
        params = json.loads(messages[-1]["content"])
        fields = schema["properties"]
        if "memory_request" in fields:
            self.classifications.append(params)
            return self.classify_behavior(params) if self.classify_behavior else {"memory_request": "absent"}
        if "supported_quotes" in fields:
            self.fact_checks.append(params)
            return self.fact_behavior(params) if self.fact_behavior else {"supported_quotes": []}
        if "autobiography" in fields:
            self.reviews.append(params)
            return self.review_behavior(params) if self.review_behavior else release_check()
        self.calls.append(params)
        if self.behavior:
            return self.behavior(params)
        lang = params["lang"]
        kind = params["intent"] if params["intent"] in ("opinion", "inference") else "answer"
        phrase = params["traits"][0]["examples"][0]["text"] if lang == "es" else "One step at a time."
        text = "Primero comprobaría la medida." if lang == "es" else "I would check the measurement first."
        return {"kind": kind, "text": f"{phrase} {text}"}


def release_check(**findings):
    return {"autobiography": "absent", "identity_conflict": "absent", "source_attribution": "absent", **findings}
