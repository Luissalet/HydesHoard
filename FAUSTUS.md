# sosia

- App ID and package `sosia`. Default loopback port 5254. The manifest is the display-name authority.
- Owner pages are the entry point for the switch, conversation, audit, and the blind style trial. The double starts off on each process start. An in-flight response is canceled at publication if the switch changed.
- The approved persona schema is vendored as `sosia/persona-sheet.v1.schema.json`. The demo adapter calls `connection_status`, then `read_persona_sheet(audience)` or `recall_persona_memory(audience, query)` using the same audience-scoped agent credential. The archive's manifest declares that its tools are outside the generic Hub proxy, so these calls use its documented loopback agent endpoint. Model requests use the shared Hub `/api/link/chat` structured-output contract. The two credential types stay separate.
- A turn rereads the sheet at the point of publication. A changed fingerprint discards the candidate and retries once with the new sheet. Denied or disabled access and inconsistent revisions fail closed. The app writes the third-party disclosure itself.
- The memory path renders the tool's literal quotes and source IDs. The application checks free-form drafts for personal recollections and conflicting identity statements. A separate structured check through the common model evaluates indirect claims in context. A recollection uses the original request to look up literal evidence. A contradictory third-party draft or an inconclusive check stops publication and audit. A citation in a non-memory draft also blocks delivery and audit. The app checks for citation markers even when the structured verdict is ordinary. It reserves evidence UUIDs anywhere in generated text, including compact forms and Unicode dash variants. It also recognizes Unicode bracketed notes and Markdown references. Only the recall path renders literal citations from the evidence returned for that audience. Non-memory turns receive the current permitted traits for style, and the audit lists the references used to prepare them.
- The audit stores delivered text and supporting metadata in the local app data directory. The owner can read the record. Replies are not sent to third parties by this app. Style trials use synthetic pairs and can run without turning on the double.

## MCP

`mcp_server.py` connects to the running local API. No agent tool turns the switch on, reads the whole audit or grades a blind packet.

| Tool | Result |
|---|---|
| `sosia_status` | Read the demo scope and owner switch. |
| `sosia_reply` | Pass `message`, optional `audience`, `lang`, `intent` and `memory_query`. Return the delivered, audited reply with references. |
| `sosia_trial_demo` | Open a synthetic A/B trial and return its undo token. |
| `sosia_trial_create` | Open a trial for supplied synthetic, independently completed pairs with `synthetic: true`. |
| `sosia_trial_read` | Read the blind packet or the reveal if the owner finished scoring. |
| `sosia_trial_undo` | Discard a synthetic trial with its undo token. |

The audit of a delivered reply is append-only. Trial data and reveal keys live in separate in-memory state. Scores summarize each dimension's human judgments and exclude abstentions from the denominator. The app generates no voice or image and makes no claim of fidelity from synthetic trials.
