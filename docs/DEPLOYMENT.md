# Deployment and data handling

This page is for agencies and other institutions evaluating Lex Balanus. It covers
where your data is stored, what leaves the machine, who can see it, and what to put
in place before more than one person uses it. It describes the code as it stands
today. Anything that is planned but not built is labelled as such.

## In brief

- **You host it, and you keep the data.** There is no Lex Balanus service. The
  project, its maintainers and FINOS receive nothing from your runs.
- **Everything is stored as plain files** in a data folder you choose.
- **Two kinds of traffic leave the machine:** calls to the AI model endpoint you
  configure (OpenRouter by default, or your own Azure, AWS or self-hosted
  endpoint), and downloads of source documents from public sites. There is no
  telemetry, analytics or automatic update check.
- **The current release is single-user and has no login.** For shared use, put it
  behind your own access controls (see [Who can see it](#who-can-see-it)).

## Where your data is stored

All working data goes in a **data folder outside the code repository**, so nothing
in it can be committed or published by accident. By default it is a
`workbench-data` folder next to your clone. To put it somewhere else, set
`WORKBENCH_DATA=/absolute/path` in `workbench-app/.env`. The app prints the
folder's location when it starts.

```
workbench-data/
├── programs/
│   └── <program-id>/
│       ├── governed/       the official record
│       ├── restricted/     interview transcripts and draft mandate material
│       └── explorations/   what-if branches
└── runs/
    └── stamps.jsonl        one line per model call
```

| Location | What it holds | Notes |
|---|---|---|
| `governed/corpus_texts/` | The source documents as fetched. `acquisition.json` records where and when each one was obtained. | May include copies of third-party texts that are not in the public domain. Keep these internal. |
| `governed/blueprint/` | A structured analysis of each source document. | |
| `governed/registers/` | Defect, gap, invariant and operation registers. | |
| `governed/decisions.log.jsonl` | An append-only log of governing decisions: what was decided, by whom, in what role, when and why. | Each entry is checked against a schema when written, and records whether the decider's identity was self-asserted or signed in (ADR-023). Nothing in the app edits or deletes entries, and a duplicate decision number is refused. |
| `governed/manifest/` | The corpus manifest and its SHA-256 checksum. | Lets you detect whether the corpus changed after a run. |
| `governed/*.json`, `*.html` | The purpose statement, blueprints, crosswalk and reports. | |
| `restricted/` | Purpose-interview transcripts and draft mandate material. | Never copied into published examples. Left out of the "share package" export. |
| `explorations/<id>/` | What-if branches. Each one has the same layout as a program. | A branch joins the official record only when someone promotes it. Branch decisions are numbered `EX-…`, never `DL-…`. |
| `runs/stamps.jsonl` | One record per model call: the task, the model requested and the model that actually answered, provider, parameters, app version, model-registry version, tokens and cost. | Stores **SHA-256 hashes** of the prompt, input and output, not the text itself. You can verify a run without keeping a second copy of the content. |

Settings live in `workbench-app/`, not in the data folder:

- `.env`: model API keys and the data-folder location. Git-ignored.
- `models.yaml`: which model handles each task, and where models are called.
- `overrides.json`: per-task model choices made in the app.

**Exports.** The app writes reports as HTML, Word and Excel, and can build a
program package in two forms:

- The **owner copy** includes `restricted/` in a clearly marked folder.
- The **share copy** leaves `restricted/` out entirely.

## What leaves the machine

**1. Model calls.** Each AI step sends a prompt to a model endpoint. The prompt
can include source text and draft analysis. For three tasks it also includes
interview content: `intake_interview`, `purpose_synthesis` and
`mandate_synthesis`. Those three are marked **sensitive**.

By default the endpoint is OpenRouter, and the app sets two privacy controls:

- Every call asks for providers that do not train on your data
  (`data_collection: deny`).
- The sensitive tasks go only to zero-data-retention endpoints. They **refuse
  to run** if none is available.

You can instead send calls to your own cloud tenant or server (see
[Using your own model endpoint](#using-your-own-model-endpoint)). There, the
sensitive tasks run only on a connection you have marked `zdr_confirmed: true`,
with the basis recorded, and reached over TLS. They refuse to run otherwise. The
app never quietly loosens this, and each sensitive call's record says how zero
data retention was secured.

Either way, what happens to the text after it arrives is governed by your
agreement with the model provider. Review its terms on data use, retention and
abuse monitoring.

**2. Source acquisition and discovery.** The app downloads documents from their
official URLs. When you ask it to find or verify sources, it also queries public
services: eCFR, the Federal Register and legislation.gov.uk. These requests carry
search terms and URLs, not your analysis.

**Nothing else.** The browser interface loads no external scripts, fonts or
trackers.

## Using your own model endpoint

Instead of OpenRouter, Lex Balanus can call models in your own cloud tenant or
on your own servers. You configure this under `settings` in
`workbench-app/models.yaml`. With nothing configured, every call goes to
OpenRouter as before.

A **connection** says where calls go and how they sign in. A **deployment**
maps a model ID your tasks use (such as `anthropic/claude-sonnet-5`) to the name
your provider knows it by. Connections are grouped by request format, so a few
cover most setups:

| `type` | Use it for | Sign-in options |
|---|---|---|
| `azure_openai` | OpenAI models in Azure OpenAI or Microsoft Foundry, in commercial Azure or Azure Government | Azure key, or managed identity (Microsoft Entra ID) |
| `anthropic` | Claude through Anthropic's Messages API: Anthropic directly, Claude in Microsoft Foundry, or Claude on Amazon Bedrock's Messages endpoint | API key, or managed identity |
| `bedrock` | Any Amazon Bedrock model through the Converse API, in commercial AWS or AWS GovCloud | IAM role (recommended), or a Bedrock API key |
| `openai_compatible` | A self-hosted model server (vLLM, Ollama and similar), an internal AI gateway, or any other OpenAI-style endpoint | API key, or none |
| `openrouter` | OpenRouter (the default) | OpenRouter key |

**Keys never go in `models.yaml`.** Put them in `workbench-app/.env`, and name the
variable with `auth.env`. The app refuses to load a `models.yaml` that contains a
key. Managed identity and IAM roles need no key at all, and are the better choice
on a server.

### Example: AWS GovCloud with an IAM role

```yaml
settings:
  connections:
    agency-bedrock:
      type: bedrock
      region: us-gov-west-1
      auth: { type: iam }              # the server's IAM role; needs: pip install -e '.[aws]'
      zdr_confirmed: false             # if true, also give zdr_basis (and zdr_reviewed_on)
  default_connection: agency-bedrock
  deployments:
    anthropic/claude-sonnet-5: { model: <Bedrock model or inference-profile ID> }
  prices:                              # USD per million tokens
    <Bedrock model or inference-profile ID>: { input: 0.0, output: 0.0 }
```

To reach Bedrock through a private (VPC) endpoint, add `endpoint:` with that
endpoint's URL.

### Example: Azure Government with managed identity, plus Claude in Foundry

```yaml
settings:
  connections:
    agency-gpt:
      type: azure_openai
      endpoint: https://<your-resource>.openai.azure.us   # .azure.com outside Azure Government
      auth: { type: managed_identity }                    # needs: pip install -e '.[azure]'
    agency-claude:
      type: anthropic
      base_url: https://<your-resource>.services.ai.azure.com/anthropic
      auth: { type: api_key, env: AZURE_FOUNDRY_KEY }     # the key itself goes in .env
  deployments:
    openai/gpt-6-sol:         { model: <your deployment name>, connection: agency-gpt }
    anthropic/claude-opus-5.5: { model: <your deployment name>, connection: agency-claude }
```

### Example: a self-hosted model server

```yaml
settings:
  connections:
    in-house:
      type: openai_compatible
      base_url: http://models.internal:8000/v1
      auth: { type: none }
  default_connection: in-house
  deployments:
    in-house-llama: { model: <model name on your server>, family: meta }
```

### What stays the same, and what to check

Every connection gets the same checks:

- **Privacy.** Sensitive tasks fail closed unless the connection has
  `zdr_confirmed: true`. Set that only if your agreement with the provider
  actually gives zero data retention for prompts (for example, an approved
  exemption from abuse monitoring). It needs `zdr_basis` (which agreement or
  approval), and you can add `zdr_reviewed_on` (when someone last checked it).
  Both are written into the record of every sensitive call, and
  `make connections` shows them.
- **Encryption in transit.** Sensitive tasks also refuse a plain `http://`
  endpoint unless it is on the same machine (`localhost`). For a private network
  you trust end to end, set `allow_insecure_http: true` on that connection.
- **Independence.** Some checks must run on a model from a different maker than
  the one that drafted the work, such as the effect classifier that reviews the
  refactor's proposals. A model's maker is the prefix of its ID
  (`anthropic/...`); for IDs without one, declare `family:`. You cannot map a
  model ID onto a deployment from another maker. If your tenant offers only one
  maker's models, those checks refuse to run rather than check their own
  maker's work, unless you use the opt-in below.
- **Structured outputs, repair and fallbacks.** These work as before. Fallbacks
  are tried in order, and the run log records which were tried.
- **Provenance.** Each call's record in `runs/stamps.jsonl` adds the
  connection, the endpoint host, the region where there is one, and the exact
  `deployment` that ran. It never records keys or tokens.
- **Cost.** OpenRouter reports cost. For other connections, add per-model
  `prices` (USD per million tokens). Without one, cost is recorded as 0 and
  marked `unpriced`, and a program budget will not run until you add a price.
- **Parameters.** Settings a provider does not accept are not sent. Each call
  records them under `params_dropped`. Some reasoning models reject
  `temperature`; set `supports_temperature: false` on their deployment.

### When you can only reach one maker's models

An administrator can permit a weaker rule, "a different model from the same
maker", for installations that can't reach a second maker (for example, an Azure
Government tenant with only OpenAI models). This takes two keys:

1. **The installation permits it**, with a reason, in `models.yaml`:

   ```yaml
   settings:
     independence:
       allow_same_maker: true
       reason: Our Azure Government tenant offers only OpenAI models
   ```

2. **A program's Program Owner opts in** for that program: Settings → Models →
   *Independent checks* → *Different model, same maker allowed*. It can be
   chosen only while the model policy is unlocked, and it **takes effect only
   when the policy is locked**. So it is always part of a ratified decision, and
   the Decision Log entry for the lock states it and the installation's reason.

Under the opt-in, a check still may not run on the same model as the work it
checks. Two model IDs that point to the same deployment count as the same model.
Presets keep each check on a different model from the same maker where one
exists. Every affected call's record in `runs/stamps.jsonl` carries an
`independence` entry: the rule applied, the models it was checked against, and
the basis.

If the administrator later withdraws permission, locked programs go back to the
strict rule straight away, and an unlocked policy that uses the opt-in can't be
locked until it is switched back.

This is a weaker safeguard. Models from one maker can share blind spots, so a
human reviewer should know when a program used it. A program's rendered documents
(blueprints, target blueprint, crosswalk) and its package cover carry a visible
notice saying so.

A task whose model has no deployment will not run on that install. The model
selector and presets refuse such models too. Run **`make connections`** after
any change. It sends one short request to each deployment, shows which
connections may carry sensitive tasks, and lists every task left without a
route.

You can map a model ID to a different version from the same maker, for
example `anthropic/claude-opus-5.5` to Claude Opus 4.8 where 5.5 is not
offered. The run log will show the version that actually ran under
`deployment`. Before you rely on results from models the prompts were not
tuned on, run the evaluation suite (`make evals`).

## Who can see it

**Today:**

- By default the app listens only on the local machine (`127.0.0.1`).
- **There is no login.** People type in their name and role (for example
  "Program Owner"). The app records what they enter, marked as self-asserted
  (ADR-023), but does not verify it.
- Everyone who can reach the app can open every program, including its
  `restricted/` interview transcripts. Operating-system file permissions can't
  change that: every web user goes through the same app process, which can read
  everything in the data folder.

So today, access is controlled only by who can reach the app at all.

**Planned, not yet built:** [`spec/spec/51-multi-user-governance-prd.md`](../spec/spec/51-multi-user-governance-prd.md)
specifies:

- sign-in through your organization's identity provider;
- program-specific roles, each recorded with its authority basis;
- per-user access to `restricted/`, enforced inside the app;
- labelling every decision made before sign-in as self-asserted.

## Recommended setups

**Pilot (one analyst)**

- Run it on a managed, encrypted laptop or workstation.
- Keep the data folder somewhere covered by your backup policy. Don't use a sync
  folder shared outside the organization.
- Use a model account and API key held by the organization, not a personal one,
  or connect to your organization's own model endpoint.

**Shared (a small, trusted team), until sign-in exists**

What the current build does and doesn't do when several people use one server:

- **Safe:** several people working at once, including on different programs.
  Each model call carries its own program's settings, and changes to one program
  are made one at a time, so decision numbers can't collide. If a long step such
  as distillation is running on a program, other changes to that program wait,
  then report "still running".
- **Not provided:** any separation between users. Everyone admitted can see and
  change every program and read every interview transcript, and the names in the
  Decision Log are whatever people type.

So:

- Admit only people who may see every program and every transcript.
- Run **one** server process. The one-change-at-a-time rule holds within a
  single process only.
- Run it on a server inside your own environment, with the data folder on
  encrypted, backed-up storage readable only by the app's service account.
- Point the app at your own model endpoint, signed in with the server's managed
  identity or IAM role rather than a stored key.
- Don't expose the port directly. Put the app behind a reverse proxy that requires
  your organization's sign-in and admits only named users. Keep the proxy's access
  log: until sign-in is built into the app, it is your record of who was connected.
- If interviews will include people who should not be visible to the whole team,
  wait for spec 51, or run those programs on a separate single-user install.

## Questions to settle before first use

- **Records retention.** The decision log, registers and reports are likely
  official records. Map them to your retention schedule.
- **Interview transcripts.** Decide before the first interview how transcripts are
  handled under your records and disclosure rules (for example FOIA), and tell
  participants.
- **Model provider terms.** Confirm that the endpoint's data use, retention and
  abuse-monitoring settings meet your policy.
- **Third-party texts.** `corpus_texts/` may hold copies of copyrighted documents.
  Keep them internal. The `make publish-examples` command already withholds them
  from anything it publishes.
- **Integrity.** Manifest checksums and the append-only log help you *detect*
  changes, but they don't *prevent* them. Protect the data folder with access
  controls and backups.
