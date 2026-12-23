# Hyde's Hoard

[Español](README.es.md)

## What it is

Hyde is a local browser app for trying a digital double in writing and by voice. It drafts replies using reviewed writing traits from a demo persona archive and lets the owner compare synthetic writing samples in a blind review. The language selector switches the interface and the language used for replies and dictation between Spanish and English.

## What it does

- **Conversation.** The owner enables replies in the browser and chooses the audience, **Just me** or **Third parties**. Each audience has its own conversation view. **Reply type** offers automatic, answer, memory, opinion and inference modes. If a send fails, the composer restores the draft or offers it separately. Hyde reads the persona sheet permitted for the selected audience and checks it again before delivering the reply. It labels opinions and inferences, and adds a digital-double disclosure to replies for third parties.
- **Dictation and playback.** Type or use **Dictate with microphone** and finish the recording to transcribe it into the message field. Under **End dictation**, keep manual stop or choose 1.2 or 2.4 seconds of silence. The browser monitors microphone levels and waits for sustained sound before timing the pause. You can still stop manually in a noisy room or when speaking quietly. Dictation works with the double on, even with playback off. Hyde submits the transcript automatically if the field is still empty, the audience and language are unchanged, and the transcript fits. On HTTP 503 with `transcription_retry`, Hyde shows a notice and retries the same recording once while the double remains enabled. If transcription is unavailable, you can dictate again or type. Enable **Read replies aloud** to hear replies as their audio is generated. **Stop voice** ends playback. Hyde remembers the setting and the selected voice profile.
- **Speech cadence.** In **Configure voice profile**, select **Import cadence from Dorian…** and choose the timing JSON file. Hyde displays the measured words per minute, playback speed and pause duration. Only spoken replies use these settings. **Remove cadence** restores the selected voice’s natural timing.
- **Disclosure and acknowledgement.** In a spoken browser turn, the default voice can read the digital-double disclosure while Hyde prepares a reply for third parties. In **Just me**, Hyde can play “One moment” when the question arrives. The owner can switch that acknowledgement off in **Configure voice profile**.
- **Cited recall.** Hyde matches natural questions to documented memories and can introduce itself with up to three excerpts. Memory replies quote evidence permitted for the selected audience, including owner statements explicitly shared with third parties. The references are available under **Memory citations**. When evidence is missing, Hyde says it does not remember.
- **Language tasks.** Ask Hyde to conjugate, translate, proofread, summarise or define text. To adapt a memory, tell Hyde which memory you want and what to do with it. A request such as “Write a short text about what you remember of that trip” looks for the memory in the archive first. The answer labels the adapted text and cites the original excerpt. If the archive has no matching source, Hyde says it does not remember. Hyde can also suggest a first-person phrase for you to say.
- **Activity log.** The owner can see delivered replies, their audience, the persona revision, supporting references and stage timings. The log stores the reply without a copy of the input prompt or the full persona sheet.
- **Blind style review.** Open **Style trial** and choose **Start demo trial** to compare synthetic A/B pairs. Rate catchphrases, turns of phrase, rhythm, humour and register. You can abstain on any dimension or on a whole pair if you recognise its authorship. The reference and double slots are revealed after submission, with separate rating and abstention counts for each dimension.
- **Style judgments for Dorian's Hoard.** From a reflection card, Dorian sends `compare_style_pair`: the owner's literal excerpts and two replies by reference. Hyde reads the two replies (Dorian's own items and the request's Atlas files through Dorian's family route), asks the common model which reply is closer to the excerpts (`left`, `right` or `tie`, with a short reason), files the judgment as a JSON file in the request's Atlas project and returns a receipt with that exact file revision, the choice, the reason and the file's digest. It answers `pending` at once and works in the background; `family_delivery_get` returns the same receipt for the same request id, also after a restart.

### Scripts

**Scripts** (`/#scripts`) prepares what you are going to say in front of the camera. Paste a text, open a document (TXT, Markdown, HTML, PDF, DOCX, ODT, RTF, EPUB or PPTX) or receive it from another app: the notes of a presentation, a chapter, a saved page. Headings are sections, and what goes in brackets is a direction that is not said. Each paragraph shows when it starts, at the pace measured in your takes or 150 words a minute, and the panel says how much is missing or left over for the length you want.

**Rehearse** opens a teleprompter beside the lens. With **Follow my voice** the text moves with what you say: skip a paragraph, go back or improvise, and it finds the place. With **Steady pace** it moves by itself. Space starts and pauses, the arrows change sentence, and the text can be made bigger or mirrored for a glass. The camera is only shown. Neither picture nor sound is recorded; Boltagon recognises each phrase, and Hyde keeps the words and the measurements on this computer.

A file dropped on the Scripts page is read in as a script, and E starts rehearsing the one on show.

When you finish, the script shows which sentences you said as written, which in other words, which you skipped and which you repeated, with the pace, the pauses, the fillers and how long each section lasted against what was expected. **Use what I said** changes a sentence of the script for the one that came out. Changes can be undone.

An agent can read a script and the measurements of its rehearsals, but not the words that were heard, and propose a shorter version: each change appears in its paragraph, to be kept or discarded.

### Voice and expression studio

**Studio** (`/#studio`) records your voice and your face in short guided sessions: readings, dialogues, an interview or silent gestures. From your takes you can choose the voice reference, correct what dictation heard, adjust the intonation of a word and, on a computer set up for it, train Boltagon and the avatar's gestures with your own examples. A trained revision replaces the previous one only when it does better on examples kept apart. Recordings stay on this computer.

The steps, thresholds and settings are in [docs/FEATURES.md](docs/FEATURES.md).

### Sync lips

In an owner conversation, enable voice and select **Sync lips**. When the avatar engine is idle, Hyde draws a moving portrait in the browser without a photo or an additional GPU. Import a cadence profile from Dorian to adjust speech rhythm as well.

Boltagon estimates twelve mouth positions from phonemes and pauses in the audio. The portrait follows the playback clock, including silences. With adaptive Ditto playback the cues help retain lip contact frames when skipping images. The photo model still drives the actual facial motion. Audio continues if cues are unavailable.

## Limits

- Conversations use the demo archive only. They require a persona credential scoped to the selected audience and access to the common model through the local Hub. The owner switch starts off on each launch. **Third parties** prepares a reply for that audience inside Hyde. Sharing it is up to the owner.
- With default-voice playback, replies for third parties include a spoken digital-double disclosure. The current implementation restricts granted voice profiles to **Just me** under its third-party watermark and synthetic-origin metadata requirements. Written replies remain available when voice is unavailable.
- Blind packets use synthetic, independently completed pairs. They stay in memory and can be reviewed with the conversation switch off. The delivered reply log is append-only.
- No item has an address of its own. The manifest declares no `x-family.open`, and the app mounts neither "Related across the family" nor "Family links": conversations run against the demo archive, blind packets stay in memory until the process ends and the reply log is an audit record, so there is no saved item for another app to open or ask about. A `hoard://hyde/...` URI opens the home page. Style judgments live in Atlas (`hoard://atlas/file/...`) and Dorian's card; Hyde only keeps their receipts in `<data_dir>/style-pairs.sqlite3`.
- Style judgments need no setup. For a request Dorian sent, Hyde reads the replies and the Atlas files and files its judgment through Dorian's loopback family route (`POST /family/comparisons/call`), which answers only for the references and the project of that request and records each call in Dorian's agent audit. No Dorian grant and no Atlas membership are needed. Hyde finds Dorian through the Hub (default `http://127.0.0.1:8741`; `HYDE_DORIAN_URL` overrides it). If Dorian does not answer, the receipt fails with `dorian_unavailable` and can be retried.

## Run

Open **Hyde's Hoard** from the local Hub. The default local address is `http://127.0.0.1:5254`.

Start the demo archive from the local Hub, then select **Prepare the demo** in Hyde. The owner can turn on the double before or after preparing the sheet. Successful setup retries a pending turn if the double is on. To revoke the managed grant and undo access settings that Hyde can still attribute to its setup, open **Demo settings** and choose **Undo demo setup**. The synthetic examples stay in the archive.

It needs Python 3.11 or later:

Windows:

```powershell
git clone https://github.com/Luissalet/HydesHoard.git
cd HydesHoard
python -m venv .venv
.venv\Scripts\python -m pip install .
.venv\Scripts\python -m hyde_hoard   # http://127.0.0.1:5254
```

Linux and macOS:

```sh
git clone https://github.com/Luissalet/HydesHoard.git
cd HydesHoard
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/python -m hyde_hoard   # http://127.0.0.1:5254
```

Demo setup uses `HYDE_DORIAN_DEMO_URL`, which defaults to `http://127.0.0.1:18743`. Hyde saves the managed credential in `<data_dir>/dorian-credential.json` and checks its expiry when it is used. Hyde can renew it if the demo archive still authorises access. Development and test installations can supply `HYDE_DORIAN_CREDENTIAL_FILE` with a loopback `url` and `token`. That file takes priority when it exists. Hyde leaves its permissions to the caller. The grant needs `persona.owner.read` for **Just me** and `persona.third_party.read` for **Third parties**.

Hyde uses the common model through the local Hub and authenticates with its own app credential. Set `HOARD_HUB_URL` if you use a different local Hub address. If a configured demo credential file is missing, Hyde shows a notice and lets the owner prepare a demo credential.

Voice and dictation use the local service at `CYRANO_URL`, which defaults to `http://127.0.0.1:5253`. Playback starts off on a fresh setup, with **Voice → Default** selected. Hyde saves both preferences.

To use **My voice**, authorise the app `hyde` when creating the profile and export its grant as JSON. Open **Configure voice profile**, choose **Import file…** and select that file (up to 64 KiB). Hyde finds the grant for `hyde` and saves it without displaying the key. You can also paste the grant and choose **Save profile**, or configure a grant file on the server with `HYDE_VOICE_PROFILE_GRANT_FILE`. Once the grant is available, select **My voice**. If the profile becomes unavailable before Hyde forwards the first PCM audio block, it shows a notice and can use the default voice for that reply. After any PCM has been forwarded, Hyde reports the interruption and ends that audio stream. The next turn can use the default voice.

The command serves Hyde on loopback. Open the address in your browser. The default data directory is `data/` next to the `hyde_hoard/` package. Set `HYDE_PORT` and `HYDE_DATA_DIR` to change the defaults, or pass `--port` and `--data-dir` to override them on launch.

## Agent connection

The manifest registers the app as `hyde`. Its stdio MCP bridge, `mcp_server.py`, connects to an already running instance. Set `HYDE_URL` to point the bridge at a specific instance. Otherwise it uses loopback with `HYDE_PORT` or port 5254. The server and bridge accept `HYDE_TOKEN_FILE` for the app credential, which defaults to `<data_dir>/mcp-token`. The bridge also accepts `HYDE_TOKEN`, which takes precedence over its file setting. When using a separate data directory, point the bridge at it with `HYDE_DATA_DIR` or set the credential file explicitly.

| MCP tool | Use |
| --- | --- |
| `hyde_status` | Read the owner switch, demo setup and voice availability. |
| `hyde_studio_status` / `hyde_studio_guide` | Check aggregate rehearsal coverage and suggest a prompt without opening devices or reading recordings. |
| `hyde_reply` | Request a written reply with references and optional live speech. The delivered text is recorded locally. |
| `hyde_voice_cancel` | Cancel live speech with the returned undo token. |
| `hyde_trial_demo` / `hyde_trial_create` | Open a blind packet from built-in or supplied synthetic pairs and receive its undo token. |
| `hyde_trial_read` | Read a blind packet or its reveal after the owner submits scores. |
| `hyde_trial_undo` | Discard a packet using its undo token. |
| `compare_style_pair` | Receive Dorian's style comparison (envelope `v`, `request_id`, `flow_id`, `origin`, `scope`, `project`, `payload` with `prompt`, `examples` and `variants`). Returns a pending, done or failed receipt. |
| `script_create` / `script_list` / `script_get` | Keep a text or a document as a script, search scripts, and read one by blocks with its times and the measurements of its rehearsals. |
| `script_edit` / `script_export` | Change a script by blocks, with undo, or return it as Markdown or text. |
| `proposal_open` / `proposal_ready` / `proposal_decide` | Propose changes to a script, so the person keeps or discards each one. |
| `family_delivery_get` | Read the receipt of a style comparison by `request_id`; `missing` for an unknown id. |

For direct HTTP integration, use `GET /api/health` for readiness, `GET /api/agent/tools` for the tool catalogue and `POST /api/agent/call` with the app bearer credential to invoke a tool. The owner controls the switch, reviews the activity log and submits blind scores in the browser. See the [agent contract](FAUSTUS.md).

## Project layout

- `hyde_hoard/` contains the API, conversation, activity log, trials and browser interface.
- `faustus-plugin.json` is the plugin manifest. `tests/` contains synthetic fixtures and checks.

## Licence

[MIT](LICENSE). See [third-party notices](THIRD_PARTY_NOTICES.md).

## Optional avatar panel

With an avatar engine configured, **Just me** shows it beside the conversation, moving with the voice. If the video is late or the engine fails, the reply is still written and spoken. The `HYDE_AVATAR_*` settings and the external relay are in [docs/FEATURES.md](docs/FEATURES.md#optional-avatar-panel).
