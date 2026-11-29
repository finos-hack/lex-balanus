"""Task registry loading (models.yaml). Every AI call site is a named task."""
from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path
from typing import Any, Literal, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class TaskConfig(BaseModel):
    phase: str
    description: str
    default_model: str
    fallbacks: list[str] = Field(default_factory=list)
    params: dict = Field(default_factory=dict)
    sensitive: bool = False
    structured_output: Optional[str] = None
    skill_version: Optional[str] = None
    must_differ_family_from: list[str] = Field(default_factory=list)


CONNECTION_TYPES = ("openrouter", "openai_compatible", "azure_openai", "anthropic", "bedrock")
_SECRET_KEYS = {"api_key", "key", "secret", "token", "password", "aws_secret_access_key"}


class AuthConfig(BaseModel):
    """How a connection authenticates. Secrets never live in models.yaml —
    only the NAME of the environment variable (set in .env) that holds them."""
    model_config = ConfigDict(extra="forbid")
    type: Literal["api_key", "managed_identity", "iam", "none"] = "api_key"
    env: Optional[str] = None        # env var holding the key (api_key)
    header: Optional[str] = None     # e.g. "api-key", "x-api-key", "Authorization"
    scope: Optional[str] = None      # token scope (managed_identity)


class ConnectionConfig(BaseModel):
    """One place model calls can go. See docs/DEPLOYMENT.md."""
    model_config = ConfigDict(extra="forbid")
    type: Literal["openrouter", "openai_compatible", "azure_openai", "anthropic", "bedrock"]
    base_url: Optional[str] = None   # openrouter / openai_compatible / anthropic
    endpoint: Optional[str] = None   # azure_openai resource URL; bedrock endpoint override (e.g. PrivateLink)
    region: Optional[str] = None     # bedrock
    auth: AuthConfig = Field(default_factory=AuthConfig)
    # Set true ONLY when your agreement with this provider gives zero data
    # retention for prompts (e.g. an approved abuse-monitoring exemption).
    # Sensitive tasks refuse to run on a connection where this is false. The
    # basis (which agreement or approval) is required and recorded on every
    # sensitive call; the review date says when someone last checked it.
    zdr_confirmed: bool = False
    zdr_basis: Optional[str] = None
    zdr_reviewed_on: Optional[date] = None
    # Sensitive tasks refuse a plain-http endpoint unless it is on this machine
    # (localhost). Set true only for a private network you trust end to end.
    allow_insecure_http: bool = False
    # Chat-completions parameter that carries the output-token limit.
    token_param: Optional[str] = None

    @model_validator(mode="after")
    def _zdr_needs_basis(self) -> "ConnectionConfig":
        if self.zdr_confirmed and not (self.zdr_basis or "").strip():
            raise ValueError("zdr_confirmed needs zdr_basis: the agreement or approval that gives zero data "
                             "retention (it is recorded on every sensitive call)")
        return self

    @model_validator(mode="before")
    @classmethod
    def _no_inline_secrets(cls, data: Any) -> Any:
        if isinstance(data, dict):
            found = sorted(k for k in data if k.lower() in _SECRET_KEYS)
            auth = data.get("auth")
            if isinstance(auth, dict):
                found += sorted(f"auth.{k}" for k in auth if k.lower() in _SECRET_KEYS)
            if found:
                raise ValueError(
                    f"secrets must not be written in models.yaml ({', '.join(found)}); put the key in "
                    "workbench-app/.env and name its variable with auth.env")
        return data


class Deployment(BaseModel):
    """Maps a model ID used in tasks/catalog to where and how it actually runs."""
    model_config = ConfigDict(extra="forbid")
    model: str                          # provider-side ID: Azure deployment name, Bedrock model/profile ID, ...
    connection: Optional[str] = None    # defaults to settings.default_connection
    family: Optional[str] = None        # model maker, for the diversity rule; default = ID prefix
    supports_temperature: bool = True   # some reasoning models reject temperature
    token_param: Optional[str] = None   # overrides the connection's


class Price(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input: float     # USD per million input tokens
    output: float    # USD per million output tokens


class IndependenceConfig(BaseModel):
    """Install-level permission for the same-maker opt-in (docs/DEPLOYMENT.md).

    Some checks must run on a model from a different maker than the one that
    drafted the work. Where an install can only reach one maker's models (e.g. an
    Azure Government tenant with only OpenAI), those checks refuse to run. Setting
    allow_same_maker lets a program's Program Owner opt in, in that program's
    locked model policy, to "a different model from the same maker" instead. It
    never applies by itself, and never outside a locked program policy."""
    model_config = ConfigDict(extra="forbid")
    allow_same_maker: bool = False
    reason: Optional[str] = None      # required when allow_same_maker is true; recorded with each decision

    @model_validator(mode="after")
    def _reason_required(self) -> "IndependenceConfig":
        if self.allow_same_maker and not (self.reason or "").strip():
            raise ValueError("independence.allow_same_maker needs a reason (why this install can't reach "
                             "another maker's models); it is recorded with every decision that uses it")
        return self


class Settings(BaseModel):
    base_url: str = "https://openrouter.ai/api/v1"
    data_collection: str = "deny"
    zdr_pool_available: bool = True
    contracts_dirs: list[str] = Field(default_factory=list)
    catalog: list[str] = Field(default_factory=list)  # extra selectable models (beyond task defaults)
    # ---- model connections (docs/DEPLOYMENT.md). With none configured, every
    # call goes to OpenRouter at base_url, exactly as before.
    connections: dict[str, ConnectionConfig] = Field(default_factory=dict)
    default_connection: Optional[str] = None
    deployments: dict[str, Deployment] = Field(default_factory=dict)
    prices: dict[str, Price] = Field(default_factory=dict)
    independence: IndependenceConfig = Field(default_factory=IndependenceConfig)

    @model_validator(mode="after")
    def _check_references(self) -> "Settings":
        names = set(self.connections) | ({"openrouter"} if not self.connections else set())
        if self.default_connection and self.default_connection not in names:
            raise ValueError(f"default_connection '{self.default_connection}' is not defined under connections")
        for mid, dep in self.deployments.items():
            if dep.connection and dep.connection not in names:
                raise ValueError(f"deployment '{mid}' names unknown connection '{dep.connection}'")
            # No cross-family aliasing: mapping anthropic/... onto a GPT deployment
            # would make provenance claim the wrong maker and defeat the
            # independence rule. Point the task at a model ID naming the real
            # model instead (models.yaml task defaults, a preset, or the selector).
            if "/" in mid and dep.family and dep.family != mid.split("/")[0]:
                raise ValueError(f"deployment '{mid}' declares family '{dep.family}', but the ID says "
                                 f"'{mid.split('/')[0]}' — map each model ID only to a deployment of that maker")
        return self


class Registry(BaseModel):
    settings: Settings
    tasks: dict[str, TaskConfig]
    registry_version: str  # sha256 of the yaml file content
    source_path: str

    def task(self, task_id: str) -> TaskConfig:
        if task_id not in self.tasks:
            raise KeyError(f"Unknown task '{task_id}' — every AI call site must be a named task in models.yaml")
        return self.tasks[task_id]

    def resolve_schema_path(self, filename: str) -> Path:
        base = Path(self.source_path).parent
        for d in self.settings.contracts_dirs:
            candidate = (base / d / filename).resolve()
            if candidate.exists():
                return candidate
        raise FileNotFoundError(
            f"structured_output schema '{filename}' not found in contracts_dirs {self.settings.contracts_dirs}"
        )


def load_registry(path: str | Path) -> Registry:
    p = Path(path)
    raw = p.read_bytes()
    doc = yaml.safe_load(raw)
    return Registry(
        settings=Settings(**(doc.get("settings") or {})),
        tasks={k: TaskConfig(**v) for k, v in (doc.get("tasks") or {}).items()},
        registry_version=hashlib.sha256(raw).hexdigest(),
        source_path=str(p),
    )
