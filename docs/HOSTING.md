# Hosting Lex Balanus for a group

Lex Balanus is built to run on one person's machine. For a workshop or a small
team, you can instead run one shared copy on a server and let people use it in
a browser. This page covers what changes when you do that, and how to do it on
[Render](https://render.com). The same settings work on any host that runs a
Python web service with a persistent disk.

## What a hosted copy needs

| Need | How |
| --- | --- |
| A password | Set `WORKBENCH_PASSWORD`. Browsers then ask for it once (any user name). The app refuses to start on Render without it. `/healthz` stays open for the host's health check. |
| The model key on the server only | Set `OPENROUTER_API_KEY` (or your own connection, see `DEPLOYMENT.md`) as a server secret. Browsers never see it. Put a spending limit on the key. |
| One process | Run a single server process. The locks that stop two people changing the same program at once are held in memory. Different programs run in parallel. |
| A persistent data folder | Set `WORKBENCH_DATA` to a folder on a persistent disk. On first start the published example programs are copied in. |
| The new interface first | A hosted copy opens the redesigned interface (`/v2`) at its address. Set `WORKBENCH_HOME=classic` to open the classic one instead; on a laptop the classic interface stays the default unless `WORKBENCH_HOME=v2`. |
| Public material only | Names typed into the app are not verified, and everything runs on one key. Do not load confidential material. |

## Render

`render.yaml` at the repo root describes the service. If your Render account can
see this repository, create a **Blueprint** from it and enter the two secrets when
asked. Otherwise create a **Web Service** from the public repository URL and copy
the settings from `render.yaml`:

- Root directory: `workbench-app`
- Build command: `pip install -e .`
- Start command: `uvicorn --factory workbench.server:create_app --host 0.0.0.0 --port $PORT`
- Instance: Standard (1 CPU, 2 GB) or larger
- Health check path: `/healthz`
- Disk: mount path `/var/data`, 1 GB
- Environment: `WORKBENCH_DATA=/var/data/workbench-data`, plus the secrets
  `OPENROUTER_API_KEY` and `WORKBENCH_PASSWORD`

Each model call's provenance stamp records the deployed commit
(`RENDER_GIT_COMMIT`), so results can be traced to the code that produced them.

## Getting work out

Each program's **Download share package** (on its menu and on the Documents page)
gives a .zip of its documents and decision log without interview transcripts. Use
that for anything you publish. The **owner package** also contains the transcripts
from the program's `restricted/` folder, so keep it for the program owner only.
