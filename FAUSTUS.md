# hyde

- App ID `hyde` and Python package `hyde_hoard`. Default loopback port 5254. The manifest is the display-name authority.
- Owner pages are the entry point for the switch, conversation, audit, and the blind style trial. The double starts off on each process start. An in-flight response is canceled at publication if the switch changed.
- The approved persona schema is vendored as `hyde_hoard/persona-sheet.v1.schema.json`. The demo adapter calls `connection_status`, then `read_persona_sheet(audience)` or `recall_persona_memory(audience, query)` using the same audience-scoped agent credential. The archive's manifest declares that its tools are outside the generic Hub proxy, so these calls use its documented loopback agent endpoint. Model requests use the shared Hub `/api/link/chat` structured-output contract. The two credential types stay separate.
- A turn rereads the sheet at the point of publication. A changed fingerprint discards the candidate and retries once with the new sheet. Denied or disabled access and inconsistent revisions fail closed. The app writes the third-party disclosure itself.
- The application routes recognized autobiographical requests and drafts to recall before free-form publication. A separate structured check through the common model evaluates indirect claims in context. The original request supplies the recall query. A contradictory third-party draft or an inconclusive check stops publication and audit. Only the recall path can cite evidence. It uses the current audience, omits malformed reference keys and third-party quotes that contradict the disclosure, and retains each eligible quote verbatim in the structured evidence. Quotes containing a closing delimiter, line break or control character appear as a single escaped string in the rendered text. Non-memory turns block generated citation markers, including evidence UUIDs, Unicode bracketed notes and Markdown references. They receive the permitted traits for style, and the audit lists the references used to prepare them.
- The audit stores delivered text and supporting metadata in the local app data directory. The owner can read the record. Replies are not sent to third parties by this app. Style trials use synthetic pairs and can run without turning on the double.

## MCP

`mcp_server.py` connects to the running local API. No agent tool turns the switch on, reads the whole audit or grades a blind packet.

| Tool | Result |
|---|---|
| `hyde_status` | Read the demo scope and owner switch. |
| `hyde_reply` | Pass `message`, optional `audience`, `lang`, `intent` and `memory_query`. Return the delivered, audited text with references and audio policy. |
| `hyde_trial_demo` | Open a synthetic A/B trial and return its undo token. |
| `hyde_trial_create` | Open a trial for supplied synthetic, independently completed pairs with `synthetic: true`. |
| `hyde_trial_read` | Read the blind packet or the reveal if the owner finished scoring. |
| `hyde_trial_undo` | Discard a synthetic trial with its undo token. |

The audit of a delivered reply is append-only. Trial data and reveal keys live in separate in-memory state. Scores summarize each dimension's human judgments and exclude abstentions from the denominator. The app delivers text only. The `audio_policy` on each new reply requires a detectable watermark and synthetic-origin metadata before any future voice consumer releases audio. The policy describes those conditions. Proof that an audio rendition meets them must come from the synthesis service. Older audit entries have no policy field. Synthetic style trials report ratings and abstentions.
