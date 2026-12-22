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

When you finish, the script shows which sentences you said as written, which in other words, which you skipped and which you repeated, with the pace, the pauses, the fillers and how long each section lasted against what was expected. **Use what I said** changes a sentence of the script for the one that came out. Changes can be undone.

An agent can read a script and the measurements of its rehearsals, but not the words that were heard, and propose a shorter version: each change appears in its paragraph, to be kept or discarded.

### Voice and expression studio

Open **Studio** or `/#studio` with FFmpeg on the server and a WebM recording browser. **Set up camera** opens a preview. **Start recording** starts a spoken prompt and a countdown. A red indicator marks each recording. Video call is a local rehearsal with a voice guide. It sends the last transcript to the shared model for one follow-up, falling back to local questions. Other modes offer readings, emotional dialogues and silent facial exercises.

Continuous mode advances on 1.8 seconds of silence after speech or a manual finish. Turns last up to 24 seconds, gestures six seconds. **Save and leave** keeps the last turn. Leaving during recording or hiding the tab discards that unfinished take and releases the devices. Completed takes stay in local app data.

Review the recording alongside the transcript under **My takes**. The last button on the player switches between Hyde and native browser controls. Expand **Avatar voice and image** to manage references. Confirm that you recorded your own voice to audition it against the current voice. Choose a tested reference or restore the original. Optional adaptive pacing uses the median words per minute of usable takes in the reply language. Imported cadence takes precedence. The managed avatar accepts a still or two seconds of silent motion. Start it again in Chat after changing the reference. Add gestures to the idle loop to combine one approved sample per emotion based on lighting and contrast. This adapts playback and references without training model weights. Recordings stay separate from the memory archive.

Open **Dorian interview** from Studio or visit `/#interview`. The guide uses coverage from the local personal archive and recent takes to suggest a situation or a choice. Reply in your own words, take a third option or tell a real story. The Hub model receives the opening situation, the last question and your reply as text to follow the thread. Select **Another situation** before recording, while listening or during the countdown to change subjects without closing the camera. Offline prompts are available when Dorian is closed. Under **My takes**, review the card text and topic, confirm these are your words and click **Propose to Dorian**. Start Dorian from the Hub if needed. The personal archive receives a private card for review containing your checked answer, topic and source reference. The question, video and audio stay in Hyde. Deleting a take leaves its card in Dorian. Chat still uses the demo persona.

In an interview, **Topic** mixes situations, watched films, shows with watched episodes, finished books and [El País](https://elpais.com/info/rss/) headlines from the past 48 hours. Pick one category to stay on it. **Another question** changes the prompt. News shows the date and source link before recording. An unavailable source falls back to a situation.

Sources are optional. Set up `interview-sources.json` in Hyde's private data directory with a boolean `news` and optional `watch` and `book` entries. Each entry contains a project reference in `project` and a profile UUID in `owner`. The local Supabase CLI must be signed in with query access to those projects. Hyde reads titles, dates, favorites, episodes watched and book ratings. It caches the results in memory for up to six hours and headlines for fifteen minutes.

With `"chat": true`, open **Conversation → Just me → My activity** and turn on the double. Ask about recent films, a book rating, favorites or a news story. The Hub model interprets the request and receives selected results for opinions or recommendations. Replies show sources and retrieval times. **Refresh** clears the cache for the next query. With chat connected, sources refresh on demand after five minutes. Replies stay in the local activity log. The demo archive remains a separate choice and is the only one available to third parties and agents.

On Windows, `HYDE_AVATAR_CPU_LIMIT` restricts the GPU avatar worker to the specified number of available logical processors and lowers its priority. With this setting, startup allows up to six minutes.

### Fine-tune intonation

In **Studio → Intonation** or `/#prosody`, select an avatar sentence or generate one with **My voice**. Select a word to highlight its segment in the waveform. **Play** plays the selection and indicates approximate boundaries. Click the waveform to seek and choose 1×, 0.75× or 0.5× playback. Drag the waveform handles or use the arrow keys to trim the playback selection. **Reset** restores the original word boundaries. **More sentences** suggests three contexts. Generated examples stay on this computer separately from training takes. Remove associated takes before deleting an example.

Set up the camera, start recording and read the complete sentence naturally. The session ends after one take. In **My takes**, adjust the word boundaries on each track. **Avatar then me** plays the excerpts in sequence. Saving boundaries preserves both original recordings. The curve shows estimated pitch in voiced frames and the bars indicate sound level on each track. Semitone changes compare median pitch in the first and last thirds of voiced frames. Initial boundaries are approximate.

Confirm the verbatim transcript. Testing a new voice reference requires an included take of at least three seconds matching the script. Authorize the private reference and listen to the regenerated sentence before enabling it for the selected word. In private browser replies using **My voice**, the first word with a preference for the same language and profile selects the reference for the whole reply. This synthesis setting is independent of training. Intonation can vary. Disabling the preference, changing the correction, excluding or deleting the take removes the association.

The owner manages examples, boundaries and preferences through `/api/studio/prosody`. Recording uses `POST /api/studio/takes` in `read` mode with `example` and zero-based `word`. `hyde_prosody_guide` suggests exercises for a supplied word. `hyde_studio_status` exposes counts without disclosing phrases, timestamps or recordings.

### Test dictation with Boltagon

Under **My takes**, play a spoken recording. In **Correct dictation**, **Boltagon original** preserves the recognition. **Your correction** starts with an editable copy of the same words. Enter what you actually said and click **Save correction**. If the original is accurate, save it unchanged. **Restore original** copies the initial recognition back into the editor. For readings, you can also view and copy the script. Proposing a checked answer to Dorian supplies a reference when the take has none.

Word error rate divides the minimum number of substitutions, omissions and insertions by the reference word count. Scoring ignores case and punctuation and keeps accents. Arrows show recognition and correction, with ∅ for a missing word. Language totals count reviewed takes only. **Retest same audio** compares the first and most recent recognition on the same WAV. Paired totals count only repeated takes.

Select desired terms and click **Add to Boltagon and use in Hyde** to add them to Boltagon's shared dictation preferences and enable hints for subsequent transcriptions in Hyde. The recognizer receives up to 1000 characters of vocabulary, newest terms first. Turn off hints in Hyde and remove terms in Boltagon's dictation settings. Deleting a recording removes its scores and leaves the vocabulary intact. Hints guide recognition without retraining the model.

When Boltagon detected no speech, **Try the full recording with more volume** uses a temporary untrimmed copy with up to 9 dB of gain. Listen to the original and check the suggested words before confirming. This preserves the audio and first recognition and leaves scores unchanged until review.

### Local Boltagon training

**Save correction** includes eligible audio and a verbatim transcript, even if the original was accurate. Submitting a Dorian card alone never enrolls a take. Gestures, silence, clipping and duplicates are excluded. Uncheck an individual take to exclude it. Changing or removing a training example retires the affected revision. In **Learning**, **Pause** interrupts work while preserving active revisions. **Restore base models** retires both adjustments and pauses the queue while keeping the recordings.

While running, Studio waits for 30 minutes of dictation and 60 minutes of voice data. Later rounds require another 15 and 30 minutes respectively. Voice requires an authorized reference and quality-checked takes at least three seconds long. A stable phrase split holds out about 20 percent with at least five distinct evaluation and ten training phrases. A revision must beat the original and active revision on the same held-out data. Dictation changes on the next Boltagon request. Voice adaptation keeps the original reference and fits a speaker vector for that profile. Listen to judge likeness.

To enable on Windows, set up a private `learning.json` in the data directory. Supply absolute paths for `root` (shared with `BOLTAGON_LEARNING_DIR`), `hub_token_file`, `python`, `worker` (training_worker.py), `whisper` (Transformers), `baseline` (CTranslate2), `qwen` and `profiles`, plus `devices` (RTX 5060 Ti UUID list). Training requires 90 seconds of availability, reserves 13,824 MiB via the Hub and uses two low-priority logical processors. GPU 0 is excluded. System pressure, queued requests and lost reservations interrupt training. Other engines keep running. If both cards are reserved, the avatar can be stopped in Conversation. Aggregate status is available through `hyde_studio_status`. Only the owner controls `/api/studio/learning` and `/api/studio/learning/include`.

In **My takes**, **Review pending** cycles through spoken recordings awaiting confirmation and drafts in the current session. Use **Save and next** or Ctrl+Enter from the editable copy. The original recognition remains available. The next take opens only after a successful save.

With gesture training configured, the managed renderer requires `HYDE_AVATAR_GPU` set to a UUID in `devices`. Hyde reserves 8192 MiB through the Hub and binds the reservation to the process. When an update is due and no other card is free, the avatar can lend its Aorus after ten idle minutes. Hyde checks the worker for activity and observes the 90-second availability period before training. Starting a conversation or switching on the avatar interrupts the update and requests the card back. The renderer needs to warm up again. Pausing training also returns the card. Stopping the engine cancels automatic recovery.

### Learning speaking gestures

In **Studio → Learning**, **Speaking gestures** tracks minutes of speech video and counts silent gestures separately. New clips of at least 1.5 seconds are enrolled when saved. **Learn my gestures from this video** can include earlier recordings or exclude a take. This is separate from transcripts, archive proposals and idle playback. Removing an enrolled example retires the affected model and deletes the video's measurements.

The first round requires five minutes of speech video. Further rounds require two more minutes each. Keep one face in view under even lighting and vary the phrases. Silent gestures help estimate which movements occur together. A temporal model relates vocal energy, periodicity and spectral content to head pose and expression changes. Both tracks come from the original recording. Local measurements are stored under `tracks`. Clips with ambiguous detections, insufficient movement or insufficient audio for a speaking example are discarded.

At least eight speaking examples are required for fitting and three for evaluation. Identical reading prompts stay in the same split. Activation requires at least a 1% reduction in normalized movement error against both neutral movement and the active fit on held-out examples. This does not measure visual likeness. On the next reply Ditto applies bounded head and expression offsets outside the mouth. The portrait and base renderer weights are preserved.

Once a revision has passed evaluation, start the avatar and choose **Compare gestures** on a spoken take. The preview uses up to three seconds of the same audio and the same portrait. The two views render in sequence and play together. **Use my gestures when speaking** switches the next reply while retaining the learned model. Request the preview with `POST /api/studio/learning/compare` using `id`. Select the model with `PUT /api/studio/learning/gestures` using `enabled`. Both routes are private and previews stay out of the library.

In `learning.json` add `motion_python` (the video engine interpreter) and `ditto` (the folder containing `code` and `checkpoints`). The same speech training resource limits and reservations apply. The owner can change enrollment with `PUT /api/studio/learning/motion` using `id` and `enabled`. The `hyde_studio_status` tool returns aggregate `learning.motion` figures.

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

With the avatar configured, **Just me** shows it in a square beside the conversation. On narrow screens it appears above the conversation. When the engine or relay supplies a resting clip, the panel plays it forward and blends the loop seam and transitions between rest and speech over up to 160 ms. A brief gap between audio blocks can keep the last speech frame for up to 160 ms. During a block, the audio output clock selects the frame by its source sample. A frame remains eligible for up to 200 ms after its sample. If no speech frame is usable, the panel shows the resting animation or the **Waiting for video** message.

Set `HYDE_AVATAR_PYTHON` to configure the local worker, which runs as a hidden background process on Windows. Use **Start avatar** and **Stop avatar** in the panel. The local talking-head engine can draw a resting clip during warm-up when a portrait is configured. The first warm-up on a new card can take over a minute. Leave both the local engine and the external relay unconfigured to keep the panel hidden. A managed engine other than the numbered engine also offers the numbered engine in the selector.

The panel checks the managed engine during startup, warm-up and while it is running. If a stopped stage still holds the worker after about 60 seconds, it can report `failed` with detail `stage_stuck`. The worker can recover if the stage exits before Hyde sees the failure. When Hyde observes a failure, it stops the managed worker and the panel shows **The engine failed**, with the cause when available. Choose **Start avatar** to launch a new worker. If a configured file or folder is missing, fix the configuration before restarting Hyde. Text and voice remain available.

| Setting | What it controls |
| --- | --- |
| `HYDE_AVATAR_PYTHON` | Python interpreter for the managed engine. |
| `HYDE_AVATAR_ENGINE` | Python file implementing the engine, such as `hyde_hoard/avatar_ditto.py`. Defaults to the numbered test engine. |
| `HYDE_AVATAR_ENGINE_ROOT` | Folder containing the local talking-head engine's `code` and `checkpoints`. |
| `HYDE_AVATAR_REFERENCE` | Portrait used by the local engine. |
| `HYDE_AVATAR_GPU` | Graphics card index in PCI order, or its UUID. |
| `HYDE_AVATAR_STEPS` | Diffusion steps, 1–50. Default 10. |
| `HYDE_AVATAR_SIZE` | Working size in pixels, 256–1920. Default 512. |
| `HYDE_AVATAR_EVERY` | Minimum interval between draws, 1–3 motion frames. Default 2. With adaptation off, the interval is fixed. Motion is computed at 25 frames per second. |
| `HYDE_AVATAR_ADAPT` | Adaptive cadence, on by default (`1`). Set to `0` for the fixed cadence from `HYDE_AVATAR_EVERY`. |

The numbered engine runs on the CPU. The local talking-head engine needs its own Python dependencies, engine code and weights. Check the licences for the weights you install. The engine logs invalid tuning values and uses the defaults.

For the external relay, set `HYDE_AVATAR_ENABLED=1` and point `HYDE_AVATAR_URL` to the local relay prefix, `http://127.0.0.1:<port>/api/apps/<avatar-id>/stream/avatar`. A loopback `/api/avatar` endpoint is also accepted. Use `HYDE_AVATAR_TOKEN_FILE` to specify its credential. By default Hyde uses its app credential. An enabled relay with a valid URL takes precedence over the managed engine.

With adaptive cadence enabled, the engine estimates when frames will be ready using a lead margin. It can skip even a catch-up frame if it expects it to be ready more than 150 ms after its display time. Before playing the reply aloud, the browser waits up to 12 seconds for video, including up to 0.8 seconds of lead after receiving the first frame. If video is unavailable, the reply can still play as speech with the written text. The avatar worker accepts up to 120 seconds of speech audio per job. A stall or cancellation can end the video earlier.
