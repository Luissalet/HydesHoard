# Hyde's Hoard

[Español](README.es.md)

## What it is

Hyde is a local browser app for trying a digital double in writing and by voice. It drafts replies using reviewed writing traits from a demo persona archive and lets the owner compare synthetic writing samples in a blind review.

## What it does

- **Conversation.** The owner enables replies in the browser and chooses the audience, **Just me** or **Third parties**. Hyde reads the persona sheet permitted for that audience and checks it again before delivering the reply. It labels opinions and inferences, and adds a digital-double disclosure to replies for third parties.
- **Dictation and playback.** Type or use **Dictate with microphone** and finish the recording to transcribe it into the message field. An empty field submits the transcript automatically. Enable **Read replies aloud** to hear replies as their audio is generated. **Stop voice** ends playback. Hyde remembers the setting and the selected voice profile.
- **Disclosure and acknowledgement.** The default voice identifies itself to third parties while Hyde prepares their reply. In **Just me**, Hyde says “One moment” when the question arrives. The owner can switch that acknowledgement off in **Configure voice profile**.
- **Cited recall.** Hyde matches natural questions to documented memories and can introduce itself with up to three excerpts. Memory replies quote evidence permitted for the selected audience, including owner statements explicitly shared with third parties. The references are available under **Memory citations**. When evidence is missing, Hyde says it does not remember.
- **Activity log.** The owner can see delivered replies, their audience, the persona revision, supporting references and stage timings. The log stores the reply without a copy of the input prompt or the full persona sheet.
- **Blind style review.** Compare a synthetic A/B packet and rate catchphrases, turns of phrase, rhythm, humour and register. You can abstain on any dimension. The reference and double slots are revealed after submission, with separate rating and abstention counts for each dimension.

## Limits

- Conversations use the demo archive only. They require a persona credential scoped to the selected audience and access to the common model through Hoard Hub. The owner switch starts off on each launch.
- The default voice reads the digital-double disclosure to third parties. Granted voice profiles are restricted to **Just me** until synthesis provides a detectable watermark and synthetic-origin metadata. Written replies remain available when voice is unavailable.
- Blind packets use synthetic, independently completed pairs. They stay in memory and can be reviewed with the conversation switch off. The delivered reply log is append-only.

## Run

Open **Hyde's Hoard** from Hoard Hub. The default local address is `http://127.0.0.1:5254`.

Start **Dorian Demo** from the Hub, then select **Prepare the demo** in Hyde. The owner can turn on the double before or after preparing the sheet. If a message is waiting, Hyde retries it after setup. To withdraw the access Hyde created, open **Demo settings** and choose **Undo demo setup**. The synthetic examples stay in the archive.

For development from a checkout with Python 3.11 or later:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install .
.venv\Scripts\python -m hyde_hoard --no-browser
```

Demo setup uses `HYDE_DORIAN_DEMO_URL`, which defaults to `http://127.0.0.1:18743`. Hyde saves the managed credential in `<data_dir>/dorian-credential.json` and renews it before expiry while Dorian still permits access. Development and test installations can supply `HYDE_DORIAN_CREDENTIAL_FILE` with a loopback `url` and `token`. That file takes priority and Hyde leaves its permissions to the caller. The grant needs `persona.owner.read` for **Just me** and `persona.third_party.read` for **Third parties**.

Hyde uses the common model through the local Hub and authenticates with its own app credential. Set `HOARD_HUB_URL` if you use a different local Hub address. If a configured demo credential file is missing, Hyde shows a notice and lets the owner prepare a demo credential.

Voice uses the local service configured in `CYRANO_URL`. The conversation starts with **Voice → Default**. To use **My voice**, authorise the app `hyde` when creating the profile in Boltagon. Copy its credentials, paste them into **Configure voice profile** and select **Save profile**, then select **My voice**. If the profile becomes unavailable, Hyde uses the default voice and shows a notice. A reply already playing is not replayed.

Data defaults to `data/`. Use `--port` and `--data-dir` to run with a separate port and directory.

## Connection with Faustus and Hoard Hub

The manifest registers the app as `hyde`. Its stdio MCP bridge, `mcp_server.py`, connects to a running instance with `HYDE_URL` and `HYDE_TOKEN_FILE` (normally `<data>/mcp-token`).

| MCP tool | Use |
| --- | --- |
| `hyde_status` | Read the owner switch, demo setup and voice availability. |
| `hyde_reply` | Request a written reply with references and optional live speech. The delivered text is recorded locally. |
| `hyde_voice_cancel` | Cancel live speech with the returned undo token. |
| `hyde_trial_demo` / `hyde_trial_create` | Open a blind packet from built-in or supplied synthetic pairs and receive its undo token. |
| `hyde_trial_read` | Read a blind packet or its reveal after the owner submits scores. |
| `hyde_trial_undo` | Discard a packet using its undo token. |

The owner controls the switch, reviews the activity log and submits blind scores in the browser. See [FAUSTUS.md](FAUSTUS.md) for the agent contracts.

## Project layout

- `hyde_hoard/` contains the API, conversation, activity log, trials and browser interface.
- `faustus-plugin.json` is the plugin manifest. `tests/` contains synthetic fixtures and checks.

## Licence

[MIT](LICENSE). See [third-party notices](THIRD_PARTY_NOTICES.md).

## Optional avatar panel

The owner conversation can show a silent, time-stamped visual stream alongside the existing audio. Set HYDE_AVATAR_ENABLED=1 and HYDE_AVATAR_URL to the gateway prefix (http://127.0.0.1:<hub-port>/api/apps/<avatar-id>/stream/avatar). A loopback /api/avatar endpoint is available for an isolated test worker. HYDE_AVATAR_TOKEN_FILE optionally supplies the credential for that endpoint. The default credential comes from the application token file. The panel remains hidden by default. Missing or delayed frames leave the placeholder while speech and text continue. Use synthetic audio in tests.

Hyde can also own the engine. Set HYDE_AVATAR_PYTHON to the engine environment's interpreter and HYDE_AVATAR_ENGINE to an engine file. Hyde starts `hyde_hoard/avatar_worker.py` with that interpreter as a hidden child process. The child listens on loopback, uses its own token and below-normal priority, and exits with Hyde. Use **Start avatar** in the panel to start the engine and **Stop avatar** to stop it. `hyde_hoard/avatar_ditto.py` is the talking-head engine (Ditto, online mode). It needs HYDE_AVATAR_ENGINE_ROOT (a folder with `code` and `checkpoints`), HYDE_AVATAR_REFERENCE (the portrait) and HYDE_AVATAR_GPU (the card index in PCI order or its UUID). It loads its models in the background, and the panel shows **Warming up the engine** until it is ready. The first run on a new card compiles kernels and can take over a minute. The adapter forces `weights_only` loads, opens the configuration pickle with an unpickler limited to numpy, refuses outbound connections, keeps frames in memory and sends JPEG frames timed by source sample. When a real engine is configured, the numbered test engine remains selectable in the panel as a fallback. Some auxiliary detector weights that the engine uses are licensed for non-commercial research only. Adapter tests use a pipeline double and run when HYDE_TEST_ENGINE_PYTHON points to the engine interpreter. If the configured interpreter or engine folder is missing, the panel reports a misconfigured engine with the cause, and text and speech continue. A failed warm-up shows its last error. A second avatar job while one is running gets 409 `engine_busy`. Engines that send JPEG frames accept frame sizes with both sides of at least 128 px and an aspect within 1:3; other sizes get 422 `unsupported_frame_size` with a message. A frame over the worker's 24 KiB limit is sent at lower quality and then smaller, with the requested aspect kept, so no frame is dropped. An engine error while a job is being cancelled is written to the worker log. Speed settings for the real engine: HYDE_AVATAR_STEPS (diffusion steps, 1 to 50, default 10), HYDE_AVATAR_SIZE (working size in pixels, 256 to 1920, default 512) and HYDE_AVATAR_EVERY (draw one frame in N, 1 to 3, default 2; motion is still computed 25 times per second). Measured on one 16 GB card, the defaults keep up with the voice at 12.5 frames per second. Out-of-range values are ignored and logged. While warming, the engine runs one silent job so that the first reply does not wait for kernel tuning. With the avatar on, the voice of a reply waits for its first video frame plus 0.8 s (at most 12 s, then it plays alone), so picture and voice start together; the acknowledgement plays at once. The engine turns speech into motion only a few seconds ahead of the frames already drawn, so the first frame does not wait behind the whole reply, and it sends a frame only if it can be shown in time: on a card that cannot keep up, the picture gets fewer frames instead of drifting behind the voice (HYDE_AVATAR_ADAPT=0 turns this off and always draws one frame in HYDE_AVATAR_EVERY). A reply can last up to 120 seconds.
