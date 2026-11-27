# hyde

A local written digital double with audience-scoped persona evidence and a blind style review. The installed name comes from `faustus-plugin.json`. [Castellano](README.es.md)

## Written conversations

The owner turns the double on in the browser. Every turn reads the permitted demo sheet for **Just me** or **Third parties** from the persona archive. The local model uses the reviewed writing style. Opinions and inferences are labeled. Memories use literal citations from the recall tool, with “I don't remember” when evidence is missing. Replies to third parties carry an application-written disclosure.

The local activity log keeps each delivered reply, its audience, the persona revision and supporting references. The typed prompt and copies of the source sheet stay out of the log.

## Blind style review

Open a synthetic A/B packet, compare each pair on five dimensions, and score or abstain. The review reveals the reference and double slots after submission. Scores report the number of ratings and abstentions separately for every dimension.

## Local setup

Run `python -m hyde_hoard` in an environment with the project's dependencies. The loopback listener defaults to port 5254. Use `--port` and `--data-dir` for an isolated instance.

Supply `HYDE_DORIAN_CREDENTIAL_FILE` pointing to a local JSON credential with `url` and `token` for a demo grant with the appropriate persona scope. The app checks the archive and scope through the credential's tool endpoint before reading a sheet. The model uses the common Hub service at the loopback `HOARD_HUB_URL`. Set `HOARD_HUB_TOKEN_FILE` when the service needs a Hub credential.

The manifest describes the stdio bridge. Run it against an already-started instance with its `HYDE_URL` and `HYDE_TOKEN_FILE`. See [agent tools and contracts](FAUSTUS.md).

## Source layout

`hyde_hoard/` contains the API, conversation, blind review and static views. `hyde_hoard/hoard_link/` vendors the shared transport and theme. `tests/` contains synthetic fixtures. License in [LICENSE](LICENSE).
