# hyde

- App ID `hyde` and Python package `hyde_hoard`. Default loopback port 5254. The manifest is the display-name authority.
- Owner pages are the entry point for the switch, conversation, audit, and the blind style trial. The double starts off on each process start. An in-flight response is canceled at publication if the switch changed.
- The approved persona schema is vendored as `hyde_hoard/persona-sheet.v1.schema.json`. The demo adapter calls `connection_status`, then `read_persona_sheet(audience)` or `recall_persona_memory(audience, query)` using the same audience-scoped agent credential. The archive's manifest declares that its tools are outside the generic Hub proxy, so these calls use its documented loopback agent endpoint. Model requests use the shared Hub `/api/link/chat` structured-output contract. The two credential types stay separate.
- A turn rereads the sheet at the point of publication. A changed fingerprint discards the candidate and retries once with the new sheet. Denied or disabled access and inconsistent revisions fail closed. The app writes the third-party disclosure itself.
- The input classifier sees the request alone and routes personal history to recall. A fresh request to the common model assesses the actual candidate in context. It receives neither the classifier's decision nor the generator's label, examples or history. Free text needs explicit findings of no autobiography, no identity conflict and no source attribution. Missing or uncertain findings and transport failures prevent free-text publication and audit. The app returns 403 without an audit entry for a conflicting third-party draft or memory quote. It supplies the disclosure for every published third-party reply.
- The recall path uses the original request or the supplied memory query. It renders only the audience-authorized excerpts returned by the tool, each with a reference, or the fixed unknown response. It never uses model-written claims in a memory reply. Third-party excerpts need independent clearance for identity. Malformed reference keys are omitted and eligible quotes remain verbatim in structured evidence. The rendered text escapes quotes that contain a closing delimiter, line break or control character as a single string. Free-text turns block generated citation markers and use the permitted traits for style. The audit lists the supporting references.
- The audit stores delivered text and supporting metadata in the local app data directory. The owner can read the record. Replies are not sent to third parties by this app. Style trials use synthetic pairs and can run without turning on the double.

## MCP

`mcp_server.py` connects to the running local API. No agent tool turns the switch on, reads the whole audit or grades a blind packet.
The Hub may send matching `name` and `tool` fields together with the agent, reason and session metadata. Direct MCP callers may still send `name` alone as the tool selector.

| Tool | Result |
|---|---|
| `hyde_status` | Read the demo scope and owner switch. |
| `hyde_reply` | Pass `message`, optional `audience`, `lang`, `intent` and `memory_query`. Return the delivered, audited text with references and audio policy. |
| `hyde_trial_demo` | Open a synthetic A/B trial and return its undo token. |
| `hyde_trial_create` | Open a trial for supplied synthetic, independently completed pairs with `synthetic: true`. |
| `hyde_trial_read` | Read the blind packet or the reveal if the owner finished scoring. |
| `hyde_trial_undo` | Discard a synthetic trial with its undo token. |

The audit of a delivered reply is append-only. Trial data and reveal keys live in separate in-memory state. Scores summarize each dimension's human judgments and exclude abstentions from the denominator. The app delivers text only. The `audio_policy` on each new reply requires a detectable watermark and synthetic-origin metadata before any future voice consumer releases audio. The policy describes those conditions. Proof that an audio rendition meets them must come from the synthesis service. Older audit entries have no policy field. Synthetic style trials report ratings and abstentions.
