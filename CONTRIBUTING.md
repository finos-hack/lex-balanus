# Contributing to Lex Balanus

Lex Balanus is a FINOS project in the Forming stage. Contributions are welcome.

## Sign off every commit (DCO)

All contributions are made under the [Developer Certificate of Origin](https://developercertificate.org/).
Sign off each commit with `git commit -s`, which adds a line like:

    Signed-off-by: Your Name <you@example.com>

By signing off you certify that you wrote the contribution, or otherwise have
the right to submit it under this project's licences.

## Versioning

The app follows Semantic Versioning. If your PR changes the app, add a line under
**Unreleased** in [CHANGELOG.md](CHANGELOG.md); that file also explains how releases
are bumped and tagged. Spec documents keep their own version headers (ADR-002).

## Licences

- Code and schemas: Apache License 2.0 (`LICENSE`)
- Written specifications under `spec/`: CC BY 4.0 (`spec/LICENSE-CC-BY-4.0.txt`)

## What not to submit

- Non-public regulatory material, or anything supplied in confidence by a
  supervised firm, an authority or a client
- The full text of third-party documents. Add a citation to the source manifest
  instead; the app fetches the document from its publisher during acquisition.
- Secrets. API keys belong in your local `.env` (see `workbench-app/.env.example`),
  never in a commit.

## Issues

Open a GitHub issue for bugs and proposals. Report security issues privately, as
described in [SECURITY.md](SECURITY.md), never in a public issue. Everyone taking
part follows the [code of conduct](CODE_OF_CONDUCT.md).
