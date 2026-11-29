"""Live check of your own model connections (Azure, Bedrock, Foundry, self-hosted).

For every model mapped under settings.deployments in models.yaml, sends one tiny
request through its connection and reports whether it answered, which endpoint
served it, and whether that connection may carry sensitive (interview) tasks.
Also lists every task whose model has NO route on this install.

  make connections
  .venv/bin/python scripts/check_connections.py

Keys are read from .env. Cost: one short request per deployment.
Exit code 0 = every task's default model is routable and every deployment answered.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
from workbench.config import load_registry  # noqa: E402
from workbench.router import ModelRouter, RouterError  # noqa: E402

PING = [{"role": "user", "content": "Reply with the single word OK."}]


def main() -> int:
    from workbench.server import load_dotenv
    load_dotenv(REPO)
    registry = load_registry(REPO / "models.yaml")
    router = ModelRouter(registry=registry, max_attempts=1, sleep=lambda s: None)
    settings = registry.settings
    ok = True

    if not settings.connections:
        print("No connections configured: every call goes to OpenRouter. Use `make models-live` instead.")
        return 0

    print("Connections:")
    for name, conn in router.connections.items():
        default = "  (default)" if name == router.default_connection else ""
        zdr = "yes" if conn.privacy_eligible(settings) else "no"
        print(f"  {name:<20} {conn.type:<18} {conn.describe().get('endpoint', ''):<45} "
              f"sensitive tasks: {zdr}{default}")
        problem = conn.privacy_problem(settings)
        if problem:
            print(f"        why not: {problem}")
        elif conn.type != "openrouter":
            reviewed = conn.cfg.zdr_reviewed_on.isoformat() if conn.cfg.zdr_reviewed_on else "no review date"
            print(f"        zero data retention: {conn.cfg.zdr_basis} ({reviewed})")

    print("\nDeployments:")
    for model_id in settings.deployments:
        route = router.route(model_id)
        payload = {"model": model_id, "messages": PING, "max_tokens": 16}
        try:
            router._check_credentials(route)
            data = router._send_one(route, payload, sensitive=False)
            reply = data["choices"][0]["message"]["content"].strip()[:20]
            print(f"  OK    {model_id:<40} -> {route.connection.name}:{route.provider_model}  ({reply!r})")
        except RouterError as e:
            ok = False
            print(f"  FAIL  {model_id:<40} -> {route.connection.name}:{route.provider_model}\n        {e}")

    print("\nTasks without a route on this install:")
    missing = [(tid, t.default_model) for tid, t in registry.tasks.items() if router.routable(t.default_model) is None]
    for tid, m in missing:
        print(f"  {tid:<28} default {m}")
    if not missing:
        print("  none")
    sensitive_blocked = [tid for tid, t in registry.tasks.items()
                         if t.sensitive and router.routable(t.default_model)
                         and not router.route(t.default_model).connection.privacy_eligible(settings)]
    if sensitive_blocked:
        print("\nSensitive tasks that will refuse to run (connection not confirmed zero-data-retention):")
        for tid in sensitive_blocked:
            print(f"  {tid}")
    return 0 if ok and not missing else 1


if __name__ == "__main__":
    raise SystemExit(main())
