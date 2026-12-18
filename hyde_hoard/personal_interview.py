"""Owner actions for Dorian's local interview. Independent of demo credentials and agent tools."""
from contextlib import contextmanager, suppress
from typing import Literal, get_args

import httpx

from .errors import DomainError

Topic = Literal["memory", "criterion", "voice", "person", "word", "chapter", "wish"]
TOPICS = get_args(Topic)
TITLES = {
    "es": ("Un recuerdo", "Mi criterio", "Mi forma de hablar", "Alguien importante",
           "Una palabra", "Un cambio en mi vida", "Un deseo"),
    "en": ("A memory", "My judgment", "How I speak", "Someone important", "A word", "A turning point", "A wish"),
}
PROMPTS = {
    "es": (
        "¿Qué detalle de un día feliz recuerdas todavía con claridad?",
        "¿Cuándo cambiaste de opinión sobre algo importante y por qué?",
        "¿Qué expresión tuya reconocerían tus amigos? Dime cómo la usarías.",
        "¿Qué costumbre aprendiste de alguien importante para ti?",
        "¿Qué significa para ti la confianza? Cuéntame un ejemplo.",
        "¿Qué decisión marcó un antes y un después en tu vida?",
        "¿Qué te gustaría que recordasen de ti las personas que te quieren?",
    ),
    "en": (
        "What detail from a happy day do you still remember clearly?",
        "When did you change your mind about something important, and why?",
        "What expression would your friends recognize as yours? How would you say it?",
        "What habit did you learn from someone important to you?",
        "What does trust mean to you? Give me an example.",
        "Which decision was a turning point in your life?",
        "What would you like the people you love to remember about you?",
    ),
}


class PersonalInterview:
    def __init__(self, transport=None):
        self.transport = transport
        self.cookies = httpx.Cookies()

    @contextmanager
    def session(self):
        # A separate, fixed local service. Never forward a bearer, browser cookie or demonstration URL.
        with httpx.Client(base_url="http://127.0.0.1:8741", trust_env=False, transport=self.transport,
                          timeout=httpx.Timeout(6, connect=1), follow_redirects=False, cookies=self.cookies,
                          headers={"X-Hoard-Request": "1", "X-Hoard-Space": "personal"}) as client:
            try:
                info = client.get("/api/session").raise_for_status().json()
                if info.get("service") != "dorian" or info.get("mode") != "local" or not client.cookies.get("hoard_session"):
                    raise ValueError
                self.cookies = httpx.Cookies(client.cookies)
                yield client
            except (httpx.HTTPError, AttributeError, KeyError, TypeError, ValueError):
                raise DomainError("studio_dorian", 503) from None

    def question(self, lang, rows, skip):
        recent = [row.get("topic") for row in rows if row["mode"] == "profile"]
        coverage = {}
        preferred = None
        try:
            with self.session() as client:
                item = client.get("/api/reflection/interview", params={"language": lang}).raise_for_status().json()
                if (item["kind"] in TOPICS and 0 < len(item["question"]) <= 260
                        and isinstance(item["question"], str)):
                    coverage = {k: int(item["coverage"].get(k, 0)) for k in TOPICS}
                    preferred = item["kind"]
        except DomainError:
            pass
        order = sorted(TOPICS, key=lambda k: (k in recent[:2], coverage.get(k, 0) + recent.count(k), k != preferred))
        topic = order[skip % len(order)]
        question = item["question"] if topic == preferred else PROMPTS[lang][TOPICS.index(topic)]
        return {"topic": topic, "text": question, "connected": bool(preferred)}

    def propose(self, key, topic, text, lang):
        title = TITLES[lang][TOPICS.index(topic)] + " · Hyde " + key[:8]
        with self.session() as client:
            # There is no confirmation, deletion, or read of personal cards here.
            try:
                result = client.post("/api/reflection/cards", json={
                    "kind": topic, "title": title, "text": text, "attribution": "owner_statement",
                    "author": "owner", "domain": "Hyde/" + key, "audiences": [],
                }).raise_for_status().json()
                if result["state"] != "proposed" or not isinstance(result["id"], str) or not result["id"]:
                    raise ValueError
            except (httpx.HTTPError, AttributeError, KeyError, TypeError, ValueError):
                raise DomainError("studio_dorian_check", 503) from None
            with suppress(httpx.HTTPError):
                client.post("/api/reflection/interview", json={"kind": topic, "action": "answered"})
            return result["id"]
