# Lex Balanus

*Formerly the Rulebook Workbench.*

A governed AI system for consolidating sprawling regulatory rulebooks. It reads a body of
rules, distills them into a faithful structured "blueprint," and supports cleaning up
(**refactor**) or reshaping (**redesign**) that blueprint under strict human-in-the-loop
governance — producing advisory working papers, never operative law. It runs locally as a
self-contained web app.

> New here? The full guide is **[workbench-app/RUN-LOCALLY.md](workbench-app/RUN-LOCALLY.md)**.
> Quickstart below.

## Quickstart — run it on your machine

Requires **Python 3.11+** and an **OpenRouter API key**
(<https://openrouter.ai/settings/keys> — put a small credit limit on it). Organizations can
instead use their own Azure, AWS or self-hosted model endpoint: see
[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md#using-your-own-model-endpoint).

```bash
# after cloning this repo:
cd workbench-app
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
cp .env.example .env                                  # then paste your OpenRouter key into .env
make app                                              # Windows / no make:
                                                      #   PYTHONPATH=src python -m uvicorn --factory workbench.server:create_app --port 8000
```

Open **<http://localhost:8000>**. Start on the **Overview** tab and the **About Lex
Balanus** guide in the left panel. Reading the finished example programs is free;
running the pipeline spends your own OpenRouter credit.

Windows notes and troubleshooting: **[workbench-app/RUN-LOCALLY.md](workbench-app/RUN-LOCALLY.md)**.

![Lex Balanus showing the program list](docs/screenshot.png)

## What's in here

- **`workbench-app/`** — the application (Python/FastAPI + a dependency-free browser UI).
  Run all commands from here.
- **`spec/`** — the governing specs, decisions log, schemas, skills and evals. The app
  reads schemas and the interview skill from here, so keep it beside `workbench-app/` —
  a clone already does.
- **`examples/`** — the published example programs (AML refactor, liquidity refactor
  and redesign). On first run the app copies these into your data folder.
- **`docs/`** — the standalone overview (HTML + PDF). See `docs/README.md`.

### Where your work is stored — outside this repo

Every program you create or run lives in a **data folder outside the git repo**, together
with the run log and exports. By default that's a `workbench-data` folder next to your
clone; set `WORKBENCH_DATA=/absolute/path` in `workbench-app/.env` to put it elsewhere.
Because it isn't inside the repo, nothing you do in the app can be committed or pushed by
accident. The app prints the data folder's location when it starts.

```
your-folder/
├── lex-balanus/               ← this repo (code, specs, published examples)
└── workbench-data/            ← your programs, run log, exports (never in git)
```

To update the public examples from your working copies: `make publish-examples`
(from `workbench-app/`), then review and commit. It only ever touches programs that
are already in `examples/`, and never copies `restricted/` or `explorations/`.

## What this is (and isn't)

An **analytical workbench with drafting support**. Everything it produces — blueprints,
registers, crosswalks, proposed drafts — is an **advisory working paper, not operative
law**. A human ratifies every governing decision; the system proposes, checks, and
records — it never enacts. Consolidated output is a recommendation to be reviewed and
adopted through your own legal and regulatory process, not a substitute for it.

Under the hood it is governed by design: per-task model routing (through OpenRouter by
default, or your own Azure, AWS or self-hosted endpoint), fail-closed privacy for sensitive tasks, schema-validated
structured outputs, a provenance stamp on every model call, and an append-only decision
log. See `spec/governance/` and `spec/spec/` for the full
specification, and `workbench-app/README.md` for the code-level overview.

## Current limitations

Lex Balanus is an advisory prototype. Before relying on it, know where its edges are:

- **Its reading of the corpus isn't independently validated yet.** Quotes in
  extractions are checked against the source text, but the *independent second census*
  (re-extracting every source with another maker's model and comparing) is configured
  but not yet wired into the pipeline, and the *blueprint self-audit* is not built.
  Both come first on the roadmap ([`spec/spec/52-post-demo-roadmap.md`](spec/spec/52-post-demo-roadmap.md), A-1 and A-2).
- **Effect classification is a human judgement, prepared by a model.** The regulatory
  baseline resolver that would establish whether a duty already exists elsewhere
  (`baseline_set_for`, spec 20 §3) is not built. Whether a change merely codifies,
  clarifies or changes the law rests on the model's draft reasoning and the reviewer.
- **One user at a time, no sign-in.** Names and roles in the Decision Log are typed in
  and recorded as self-asserted (ADR-023). Anyone who can reach the app can open every
  program, including interview transcripts. Organizational sign-in, program roles and
  per-user access are specified in
  [`spec/spec/51-multi-user-governance-prd.md`](spec/spec/51-multi-user-governance-prd.md)
  but not built. See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for what a small team
  can safely do today.
- **Your own model endpoints are tested only against simulated responses.** The Azure,
  Microsoft Foundry, Amazon Bedrock and self-hosted connections have not yet been run
  against real accounts. Run `make connections` and the evaluation suite before relying
  on them. The prompts were tuned mostly on Claude models.
- **The example programs are demonstrations.** Third-party rule text is cited, not
  redistributed, and identity in their decision logs is self-asserted.

## Governance & privacy

- **Human-in-the-loop.** Governing decisions require explicit ratification with a recorded
  rationale (append-only decision log).
- **No secrets in this repo.** Model API keys live only in a local `.env`
  (git-ignored); copy `workbench-app/.env.example` to create it. The app refuses to load
  a `models.yaml` that contains a key.
- **Restricted stores stay local.** Interview transcripts and other sensitive per-program
  material are written to git-ignored `programs/*/restricted/` directories and are not
  published here.
- **Deploying it in an organization?** See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) for
  where data is stored, what leaves the machine, who can see it, and recommended setups.

## Project status

Lex Balanus is being contributed to [FINOS](https://www.finos.org/) and is in the
Forming stage. Its earlier development history is not part of this repository.

## Licensing

- Code and schemas: [Apache License 2.0](LICENSE)
- Written specifications under `spec/`: [CC BY 4.0](spec/LICENSE-CC-BY-4.0.txt)
- Regulatory source texts in `examples/`: United States government works in the
  public domain, not covered by the Apache licence
- Third-party documents (FINRA rules and notices, and Federal Reserve Banks pages) are
  not included, and quotations from them are redacted in the published examples, each
  replaced by a marker. Every such document is cited by URL. The Federal Reserve Banks
  pages download automatically when acquisition runs. FINRA's website blocks automated
  downloads, so open those pages in a browser, save them, and add each one with
  **Upload the document** on the Source corpus step.

See [NOTICE](NOTICE) for details.

## Contributing

Contributions are welcome. Every commit needs a DCO sign-off (`git commit -s`).
See [CONTRIBUTING.md](CONTRIBUTING.md).

## AI assistance

Much of the code in this repository was written with AI coding tools, under human
direction and review.
