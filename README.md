# Hyde's Hoard

[Español](README.es.md)

## What it is

Hyde is a local browser app for trying a written digital double. It drafts replies using reviewed writing traits from a demo persona archive and lets the owner compare synthetic writing samples in a blind review.

## What it does

- **Written conversation.** The owner enables replies in the browser and chooses the audience, **Just me** or **Third parties**. Hyde reads the persona sheet permitted for that audience and checks it again before delivering the reply. It labels opinions and inferences, and adds a digital-double disclosure to replies for third parties.
- **Cited recall.** Memory replies quote evidence permitted for the selected audience and cite its references. When evidence is missing, Hyde says it does not remember.
- **Activity log.** The owner can see delivered replies, their audience, the persona revision and supporting references. The log stores the reply without a copy of the input prompt or the full persona sheet.
- **Blind style review.** Compare a synthetic A/B packet and rate catchphrases, turns of phrase, rhythm, humour and register. You can abstain on any dimension. The reference and double slots are revealed after submission, with separate rating and abstention counts for each dimension.

## Limits

- Conversations use the demo archive only. They require a persona credential scoped to the selected audience and access to the common model through Hoard Hub. The owner switch starts off on each launch.
- Hyde delivers text only, in the app or to the calling agent.
- Blind packets use synthetic, independently completed pairs. They stay in memory and can be reviewed with the conversation switch off. The delivered reply log is append-only.

## Run

Open **Hyde's Hoard** from Hoard Hub. The default local address is `http://127.0.0.1:5254`.

For development from a checkout with Python 3.11 or later:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install .
.venv\Scripts\python -m hyde_hoard --no-browser
```

Set `HYDE_DORIAN_CREDENTIAL_FILE` to a local JSON credential with the persona archive's loopback `url` and `token`. The demo grant needs `persona.owner.read` for **Just me** or `persona.third_party.read` for **Third parties**. Hyde uses the common model through the loopback `HOARD_HUB_URL`. Set `HOARD_HUB_TOKEN_FILE` if that endpoint needs a Hub credential.

Data defaults to `data/`. Use `--port` and `--data-dir` to run with a separate port and directory.

## Connection with Faustus and Hoard Hub

The manifest registers the app as `hyde`. Its stdio MCP bridge, `mcp_server.py`, connects to a running instance with `HYDE_URL` and `HYDE_TOKEN_FILE` (normally `<data>/mcp-token`).

| MCP tool | Use |
| --- | --- |
| `hyde_status` | Read the owner switch and demo scope. |
| `hyde_reply` | Request a written reply with its references. A delivered reply is recorded locally. |
| `hyde_trial_demo` / `hyde_trial_create` | Open a blind packet from built-in or supplied synthetic pairs and receive its undo token. |
| `hyde_trial_read` | Read a blind packet or its reveal after the owner submits scores. |
| `hyde_trial_undo` | Discard a packet using its undo token. |

The owner controls the switch, reviews the activity log and submits blind scores in the browser. See [FAUSTUS.md](FAUSTUS.md) for the agent contracts.

## Project layout

- `hyde_hoard/` contains the API, conversation, activity log, trials and browser interface.
- `faustus-plugin.json` is the plugin manifest. `tests/` contains synthetic fixtures and checks.

## Licence

[MIT](LICENSE). See [third-party notices](THIRD_PARTY_NOTICES.md).
