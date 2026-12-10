# Changelog

All notable changes to the Lex Balanus app (`workbench-app/`) are recorded here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the
app uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Spec documents under `spec/` are versioned separately, in their own headers (ADR-002).

## How to version a change

- The version lives in one place: `workbench-app/src/workbench/__init__.py` (`__version__`).
  `pyproject.toml` and the API (`/docs`, `/healthz`) read it from there.
- Every PR that changes the app adds a line under **Unreleased**.
- When releasing, pick the bump, move the Unreleased lines under a new heading, set
  `__version__`, merge, then tag the merge commit `vX.Y.Z` and publish a GitHub release
  with the same notes.
  - **Patch** (1.0.0 → 1.0.1): bug fixes, wording, no new behaviour.
  - **Minor** (1.0.0 → 1.1.0): new features or options; existing programs and data still work.
  - **Major** (1.0.0 → 2.0.0): a change that breaks existing program folders, governed
    artifact formats, the API, or configuration, so users must migrate.

## [Unreleased]

## [1.0.0] - 2026-12-10

First versioned release: the app as demonstrated (dual-mode workbench v1).

### Added
- Phases P0–P4: purpose elicitation, frozen corpus manifest, blueprint distillation,
  refactor and redesign passes, alignment crosswalk, with a decision log for every
  ratification.
- Model routing via OpenRouter or the organisation's own endpoints (Azure, Bedrock,
  self-hosted).
- Password-protected hosting option (Render) and light-mode hosted interface.
- Version reported by `/healthz` and the API docs.

[Unreleased]: https://github.com/finos-hack/lex-balanus/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/finos-hack/lex-balanus/releases/tag/v1.0.0
