"""Inputs to the written and blind-review flows."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Audience = Literal["owner", "third_party"]
Language = Literal["es", "en"]
VoiceProfileId = Annotated[str, Field(pattern=r"^(default|[0-9a-f]{32})$")]
Intent = Literal["auto", "answer", "memory", "opinion", "inference"]
Outcome = Literal["answer", "memory", "opinion", "inference"]
StyleContext = Literal["general", "casual", "formal", "technical", "intimate"]
Dimension = Literal["catchphrases", "turns_of_phrase", "rhythm", "humor", "register"]
Grade = Literal["match", "partial", "no_match", "abstain"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class PreviousAnswer(StrictModel):
    request: str = Field(min_length=1, max_length=1000)
    answer: str = Field(min_length=1, max_length=3500)


class Turn(StrictModel):
    message: str = Field(min_length=1, max_length=1000)
    audience: Audience = "owner"
    lang: Language = "es"
    intent: Intent = "auto"
    memory_query: str | None = Field(default=None, min_length=1, max_length=500)
    speak: bool = False
    voice_profile: VoiceProfileId | None = None
    previous: PreviousAnswer | None = None


class Draft(StrictModel):
    kind: Outcome
    text: str = Field(max_length=3000)


class CountedAdviceDraft(StrictModel):
    kind: Outcome
    items: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(min_length=2, max_length=8)


class TimedPlanBlock(StrictModel):
    minutes: int = Field(gt=0)
    action: str = Field(min_length=1, max_length=300)


class TimedPlanDraft(StrictModel):
    kind: Outcome
    blocks: list[TimedPlanBlock] = Field(min_length=2, max_length=8)


class InputCheck(StrictModel):
    memory_request: Literal["present", "absent", "uncertain"]
    recall_queries: list[Annotated[str, Field(min_length=3, max_length=100)]] = Field(
        default_factory=list, max_length=3,
    )
    relevant_extracts: list[Annotated[int, Field(ge=1)]] = Field(default_factory=list, max_length=3)
    specific_fact: bool = False
    task_request: bool = False


class FactCheck(StrictModel):
    supported_quotes: list[Annotated[int, Field(ge=1)]] = Field(max_length=3)


Finding = Literal["present", "absent", "uncertain"]


class ReleaseCheck(StrictModel):
    autobiography: Finding
    identity_conflict: Finding
    source_attribution: Finding


class Switch(StrictModel):
    enabled: bool


class Evidence(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=False)
    source_id: str = Field(min_length=1)
    quote: str = Field(min_length=1)
    claim_id: str | None = None
    card_id: str | None = None
    kind: Literal["owner_statement", "reviewed_memory"]


class StylePair(StrictModel):
    prompt_id: str = Field(min_length=1, max_length=100)
    context: StyleContext
    owner_reply: str = Field(min_length=1, max_length=8000)
    replica_reply: str = Field(min_length=1, max_length=8000)
    owner_authored: Literal[True]
    independently_completed: Literal[True]


class TrialInput(StrictModel):
    synthetic: Literal[True]
    pairs: list[StylePair] = Field(min_length=1, max_length=25)


class PairReview(StrictModel):
    dimensions: dict[Dimension, Grade]
    identity_known: bool = False


class TrialReview(StrictModel):
    pairs: dict[str, PairReview]


class UndoTrial(StrictModel):
    undo_token: str = Field(min_length=1, max_length=128)
