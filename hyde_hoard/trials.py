"""Blind style comparisons from synthetic text, independent of decision scoring."""

import re
from secrets import randbits, token_urlsafe
from threading import RLock
from uuid import uuid4

from .errors import DomainError
from .models import TrialInput, TrialReview

RUBRIC = ("catchphrases", "turns_of_phrase", "rhythm", "humor", "register")
VALUES = {"match": 1, "partial": 0.5, "no_match": 0}


class Trials:
    def __init__(self):
        self._lock = RLock()
        self._packets = {}
        self._keys = {}
        self._undo = {}

    def create(self, inputs: TrialInput) -> dict:
        ids = [pair.prompt_id for pair in inputs.pairs]
        if len(set(ids)) != len(ids):
            return {"status": "abstain", "reason": "duplicate_prompt"}
        eligible = [pair for pair in inputs.pairs if all(len(re.findall(r"\b\w+\b", text)) >= 40
                    for text in (pair.owner_reply, pair.replica_reply))]
        if len(eligible) < 5 or len({pair.context for pair in eligible}) < 2:
            return {"status": "abstain", "reason": "insufficient_sample"}
        blind, key = [], {}
        for pair in eligible:
            owner_slot = "b" if randbits(1) else "a"
            key[pair.prompt_id] = owner_slot
            a, b = (pair.owner_reply, pair.replica_reply) if owner_slot == "a" else (pair.replica_reply, pair.owner_reply)
            blind.append({"prompt_id": pair.prompt_id, "context": pair.context, "a": a, "b": b})

        trial_id, undo = uuid4().hex, token_urlsafe(24)
        packet = {"id": trial_id, "status": "awaiting_blind_review", "rubric": list(RUBRIC),
                  "pairs": blind, "omitted_pairs": len(inputs.pairs) - len(eligible)}
        with self._lock:
            self._packets[trial_id] = packet
            self._keys[trial_id] = key
            self._undo[undo] = trial_id
        return {**packet, "undo_token": undo}

    def read(self, trial_id: str) -> dict:
        with self._lock:
            if trial_id not in self._packets:
                raise DomainError("trial_not_found", 404)
            return self._packets[trial_id]

    def finish(self, trial_id: str, review: TrialReview) -> dict:
        with self._lock:
            packet = self.read(trial_id)
            if packet["status"] != "awaiting_blind_review":
                raise DomainError("trial_already_reviewed", 409)
            key = self._keys[trial_id]
            if not review.pairs.keys() <= key.keys():
                raise DomainError("unknown_pair", 422)
            ratings = {}
            for prompt_id in key:
                pair = review.pairs.get(prompt_id)
                grades = {} if not pair or pair.identity_known else pair.dimensions
                ratings[prompt_id] = {dimension: grades.get(dimension, "abstain") for dimension in RUBRIC}

            scores = {}
            for dimension in RUBRIC:
                values = [VALUES[grade] for grades in ratings.values() if (grade := grades[dimension]) in VALUES]
                scores[dimension] = {
                    "score": sum(values) / len(values) if values else None,
                    "evaluated": len(values),
                    "abstained": len(key) - len(values),
                }
            result = {**packet, "status": "revealed", "ratings": ratings, "scores": scores, "reveal": key}
            self._packets[trial_id] = result
            del self._keys[trial_id]
            return result

    def undo(self, token: str) -> dict:
        with self._lock:
            trial_id = self._undo.pop(token, None)
            if trial_id is None:
                raise DomainError("invalid_undo_token", 404)
            del self._packets[trial_id]
            self._keys.pop(trial_id, None)
            return {"id": trial_id, "status": "discarded"}
