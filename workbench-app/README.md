# workbench-app

The application code for Lex Balanus (formerly the Rulebook Workbench): a Python/FastAPI
server with a dependency-free browser UI. The product scope is governed by
`../spec/spec/40-prototype-prd.md` and the later specs it links to; this README is
operational only.

> To install and run the app, follow **[RUN-LOCALLY.md](RUN-LOCALLY.md)**.

## What is here

| Area | Modules (`src/workbench/`) |
|---|---|
| Model routing | `router.py` + `providers.py` — per-task routing over configurable connections (OpenRouter by default; Azure OpenAI, Anthropic Messages, Amazon Bedrock Converse, or any OpenAI-compatible endpoint — see `../docs/DEPLOYMENT.md`). Every AI call site is a named task in `models.yaml`; model resolution runs program override → user toggle → default; model diversity is enforced against the runs actually used; sensitive tasks fail closed (ADR-016); structured outputs are schema-validated; every call carries a schema-validated provenance stamp (ADR-015); per-program cost meter with a hard stop. `presets.py` and `policy.py` hold model presets and the per-program ratified model policy |
| Governance | `gates.py` (the ADR-013 waiver taxonomy, with a non-waivable minimum and no generic waive function) · `storage.py` (governed / restricted store split, append-only decision log) · `contracts/` (typed data contracts) |
| Phase 0 — scope | Purpose-elicitation interview (the skill in `../spec/skills/` runs verbatim) and typed Purpose Statement synthesis · `purpose_report.py` (owner and share copies, ADR-010/ADR-018) |
| Phase 1 — corpus | `discover.py` (assisted source discovery) · `acquire.py` (document acquisition) · `manifest.py` (freeze and hash) · `corpus_report.py` |
| Phase 2 — distill | `distill.py` (per-item extraction, claim verification, defect detection) · `defect_report.py` · `fields.py` (field-level comparison, ADR-020) |
| Phase 3 — refactor / redesign | `refactor.py` (operation proposals, effect-class routing, review queue) · `redesign.py` (Mandate, misalignment register, change-class moves with objective hooks) |
| Phase 4 — align | `crosswalk.py` (the two-way crosswalk and its effect-class audit) · `render.py` · `xlsx_write.py` |
| Programs and data | `datadir.py` (the data folder outside the repo; seeding and publishing examples) · `programs_admin.py` · `explorations.py` (branches outside the official record, ADR-019) · `package.py` (share packages) |
| Server and UI | `server.py` and `static/` (the main interface, the redesigned interface at `/v2`, and the in-app guides) |

## Common commands

Run from this folder, with the virtual environment active.

```
make check            # offline test suite (mocked model transport); must be green
make app              # start the app at http://localhost:8000
make smoke            # one live routed, stamped model call (fractions of a cent)
make models           # verify models.yaml IDs against the live OpenRouter catalog
make connections      # live check of your own endpoints (Azure, Bedrock, self-hosted), if configured
make models-updates   # list newer releases of every model named in models.yaml
make evals            # live skill evaluation suite (ADR-011); results land in evals-out/
make publish-examples # copy your working copies of the published examples into ../examples/
```

`make smoke`, `make models`, `make evals` and any pipeline run need an
`OPENROUTER_API_KEY` in `.env` (copy `.env.example`).

## Layout

```
models.yaml        task registry: every AI call site, its default model, fallbacks and privacy flag
overrides.json     per-task model toggles
src/workbench/     the application (see the table above)
tests/             offline test suite
scripts/           smoke, model-catalog checks, evals, publish-examples
evals-out/         results of the last live eval run
```

Programs, run logs and exports are written to the data folder outside the repo (see
`../README.md`), never inside `workbench-app/`.

## Status

The app runs both modes end to end: refactor and redesign, from the Phase 0 interview
through the crosswalk. The PRD's milestone plan (M0–M5) describes how it was built; later
additions are specified in `../spec/spec/5x-*.md` and recorded in
`../spec/governance/DECISIONS.md`. One stated limitation stands: the `baseline_set_for`
resolver (`../spec/spec/20-profile-regulatory.md` §3) is specified but not built, so
effect classification is performed by human reviewers, and every Target Blueprint
discloses this.
