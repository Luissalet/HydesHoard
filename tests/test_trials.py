from fastapi.testclient import TestClient

from hyde_hoard.api import create_app
from hyde_hoard.demo import style_demo
from hyde_hoard.models import TrialInput
from hyde_hoard.trials import RUBRIC, Trials

WRITE = {"X-Hoard-Request": "1"}
AGENT = {"Authorization": "Bearer style-demo-test-token"}


def client_for(path):
    return TestClient(create_app(path, port=17931, token="style-demo-test-token"),
                      base_url="http://127.0.0.1:17931", client=("127.0.0.1", 5000))


def test_blind_review_scores_each_dimension_and_reveals_after_owner_rating(tmp_path):
    with client_for(tmp_path) as client:
        client.get("/api/session").raise_for_status()
        packet = client.post("/api/trials/demo", headers=WRITE).raise_for_status().json()
        trial_id = packet["id"]
        assert len(packet["pairs"]) == 5 and packet["rubric"] == list(RUBRIC)
        assert all(set(pair) == {"prompt_id", "context", "a", "b"} for pair in packet["pairs"])
        assert not any(k in packet for k in ("reveal", "scores", "owner_reply", "ratings"))
        assert "undo_token" not in client.get(f"/api/trials/{trial_id}").json()

        pairs = [pair["prompt_id"] for pair in packet["pairs"]]
        payload = {"pairs": {
            pairs[0]: {"dimensions": {"rhythm": "match", "register": "partial"}},
            pairs[1]: {"dimensions": {"rhythm": "no_match"}},
            pairs[2]: {"dimensions": {"rhythm": "match"}, "identity_known": True},
        }}
        revealed = client.post(f"/api/trials/{trial_id}/review", headers=WRITE, json=payload).raise_for_status().json()
        assert revealed["status"] == "revealed"
        assert revealed["scores"]["rhythm"] == {"score": .5, "evaluated": 2, "abstained": 3}
        assert revealed["scores"]["register"] == {"score": .5, "evaluated": 1, "abstained": 4}
        assert revealed["scores"]["humor"] == {"score": None, "evaluated": 0, "abstained": 5}
        assert all(grade == "abstain" for grade in revealed["ratings"][pairs[2]].values())
        original = {pair.prompt_id: pair.owner_reply for pair in style_demo().pairs}
        for pair in revealed["pairs"]:
            name = pair["prompt_id"]
            assert pair[revealed["reveal"][name]] == original[name]
        assert client.post(f"/api/trials/{trial_id}/review", headers=WRITE, json=payload).status_code == 409
        assert client.post("/api/trials/undo", headers=WRITE, json={"undo_token": packet["undo_token"]}).json()["status"] == "discarded"
        assert client.get(f"/api/trials/{trial_id}").status_code == 404


def test_short_low_context_and_repeated_samples_abstain():
    trial = Trials()
    pairs = style_demo().pairs
    assert trial.create(TrialInput(synthetic=True, pairs=pairs[:4]))["reason"] == "insufficient_sample"
    assert trial.create(TrialInput(synthetic=True, pairs=[*pairs, pairs[0]]))["reason"] == "duplicate_prompt"
    short = [p.model_copy(update={"owner_reply": "Brief sample."}) for p in pairs]
    assert trial.create(TrialInput(synthetic=True, pairs=short))["reason"] == "insufficient_sample"
    same = [p.model_copy(update={"context": "formal"}) for p in pairs]
    assert trial.create(TrialInput(synthetic=True, pairs=same))["reason"] == "insufficient_sample"


def test_tool_packet_has_no_key_and_agent_cannot_grade(tmp_path):
    with client_for(tmp_path) as client:
        packet = client.post("/api/agent/call", headers=AGENT, json={
            "name": "hyde_trial_demo",
        }).raise_for_status().json()
        trial_id = packet["id"]
        assert "reveal" not in packet
        assert client.post(f"/api/trials/{trial_id}/review", headers={**WRITE, **AGENT}, json={"pairs": {}}).status_code == 401
        undone = client.post("/api/agent/call", headers=AGENT, json={
            "name": "hyde_trial_undo", "arguments": {"undo_token": packet["undo_token"]},
        }).raise_for_status().json()
        assert undone["status"] == "discarded"


def test_english_demo_creates_a_full_blind_packet():
    packet = Trials().create(style_demo("en"))
    assert packet["status"] == "awaiting_blind_review" and len(packet["pairs"]) == 5
    assert {pair["prompt_id"] for pair in packet["pairs"]} >= {"greenhouse", "station"}
