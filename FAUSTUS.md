# hyde

- App ID `hyde` and Python package `hyde_hoard`. Default loopback port 5254. The manifest is the display-name authority.
- Owner pages are the entry point for the switch, conversation, audit, and the blind style trial. The double starts off on each process start. An in-flight response is canceled at publication if the switch changed.
- The approved persona schema is vendored as `hyde_hoard/persona-sheet.v1.schema.json`. The demo adapter rejects the personal archive port and calls `connection_status`, then `read_persona_sheet(audience)` or `recall_persona_memory(audience, query)` using the same audience-scoped agent credential. The archive's manifest declares that its tools are outside the generic Hub proxy, so these calls use its documented loopback agent endpoint. Model requests use the shared Hub `/api/link/chat` structured-output contract. The two credential types stay separate.
- A turn rereads the sheet at the point of publication. A changed fingerprint discards the candidate and retries once with the new sheet. Denied or disabled access and inconsistent revisions fail closed. The app writes the third-party disclosure itself.
- The input classifier sees the request alone and routes personal history to recall. A fresh request to the common model assesses the actual candidate in context. It receives neither the classifier's decision nor the generator's label, examples or history. Free text needs explicit findings of no autobiography, no identity conflict and no source attribution. Missing or uncertain findings and transport failures prevent free-text publication and audit. The app returns 403 without an audit entry for a conflicting third-party draft or memory quote. It supplies the disclosure for every published third-party reply.
- The recall path uses the original request or the supplied memory query. It renders only the audience-authorized excerpts returned by the tool, each with a reference, or the fixed unknown response. It never uses model-written claims in a memory reply. Third-party excerpts need independent clearance for identity. Malformed reference keys are omitted and eligible quotes remain verbatim in structured evidence. The rendered text escapes quotes that contain a closing delimiter, line break or control character as a single string. Free-text turns block generated citation markers and use the permitted traits for style. The audit lists the supporting references.
- The audit stores delivered text and supporting metadata in the local app data directory. The owner can read the record. Replies are not sent to third parties by this app. Style trials use synthetic pairs and can run without turning on the double.

## MCP

`mcp_server.py` connects to the running local API. No agent tool turns the switch on, reads the whole audit or grades a blind packet.
The Hub may send matching `name` and `tool` fields together with the agent, reason and session metadata. Direct MCP callers may still send `name` alone as the tool selector.

| Tool | Result |
|---|---|
| `hyde_status` | Read the demo scope, owner switch and voice state. `voice.available` reports whether the synthesis service can accept work. `voice.enabled` reports the owner's saved preference. |
| `hyde_reply` | Pass `message`, optional `audience`, `lang`, `intent` and `memory_query`. Return the delivered, audited text with references and audio policy. Pass `speak: true` for audio and optionally `voice_profile` to select `default` or the configured grant's ID. |
| `hyde_voice_cancel` | Pass `undo_token` from a voice receipt to request cancellation. |
| `hyde_trial_demo` | Open a synthetic A/B trial and return its undo token. |
| `hyde_trial_create` | Open a trial for supplied synthetic, independently completed pairs with `synthetic: true`. |
| `hyde_trial_read` | Read the blind packet or the reveal if the owner finished scoring. |
| `hyde_trial_undo` | Discard a synthetic trial with its undo token. |

The audit of a delivered reply is append-only. Trial data and reveal keys live in separate in-memory state. Scores summarize each dimension's human judgments and exclude abstentions from the denominator. Older audit entries have no policy field. Synthetic style trials report ratings and abstentions.

## Voice

- The owner sets `enabled` and `voice_profile` through `PUT /api/voice/settings`. Hyde saves them to `voice-settings.json` in its data directory. The voice toggle defaults to off and controls synthesis from both the browser and agents. Dictation works independently while the double is enabled.
- Hyde queues the published text with `wait: false` at Boltagon's `POST /api/voice/speak`. The third-party text starts with the spoken disclosure. The built-in sample is allowed for both audiences. A separately granted profile is blocked for third parties because the existing `audio_policy` requires a verifiable watermark and synthetic-origin metadata. Hyde needs proof from the synthesis service before allowing that profile for third parties.
- `hyde_reply` with `speak: true` adds a `voice` object. Accepted jobs include `job_id`, `stream_url`, `cancel_url` and `undo_token`. Skipped, blocked or unavailable synthesis includes a machine-readable `reason` and the same written reply. Job links use the app's loopback origin and live for 30 minutes or until Hyde restarts. Agent streams use the same bearer as agent calls. Browser streams use the owner session.
- `GET /api/voice/jobs/{job_id}/stream` relays NDJSON `start`, `audio` and `end` events. The page schedules mono PCM16 audio blocks through Web Audio while the stream is arriving. It renders the full text first. **Stop voice** stops queued browser audio and sends `DELETE /api/voice/jobs/{job_id}` to cancel the upstream job.
- `POST /api/voice/transcribe?lang=es|en` takes the recorded audio body with its media type and returns `{ "text": "…" }`. Hyde forwards it as multipart to Boltagon's `POST /v1/audio/transcriptions`. The browser retries that same recording once on `transcription_retry` after a 503, with a visible notice. Hyde keeps the recording in memory for the request.
- Configure `CYRANO_URL` for the local voice service. The owner can paste Boltagon's profile credentials into **Configure voice profile**. Hyde sends only the grant for `hyde` to its owner-only `PUT /api/voice/profile` and stores it locally. Installations can provide a fallback private grant `{ "profile_id": "…", "app_id": "hyde", "key": "…" }` via `HYDE_VOICE_PROFILE_GRANT_FILE`. The default sample requires no grant.
