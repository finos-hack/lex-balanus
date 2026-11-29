# 51 — Multi-user governance

| | |
|---|---|
| **Status** | Draft 0.3 — candidate, not commitment |
| **Date** | 2026-11-21 (0.2: 2026-07-21) |
| **Scope** | v2 backlog B1: sign-in, program roles and authority, restricted access, concurrency |
| **Intended scale** | One organization or team on one shared instance (tens of users) |
| **Governance** | ADR-023 (identity assurance) is a prerequisite; further ADRs listed in §14 |
| **Companion** | `51b-per-user-openrouter-prd.md` — optional per-user OpenRouter credentials, built on this spec |

> **Change in 0.3.** Version 0.2 combined sign-in with per-user OpenRouter keys.
> Since ADR-021, model calls go through a connection the deploying organization
> configures (OpenRouter, Azure OpenAI, Microsoft Foundry, Amazon Bedrock or a
> self-hosted server). Organizations need sign-in, roles and access control whatever
> their model provider; few will fund AI work through individual staff accounts. This
> spec is therefore the provider-neutral core. Per-user OpenRouter credentials moved,
> largely unchanged, to 51b, for small groups without their own model tenant.

## 1. Summary

Add authenticated, program-scoped access to Lex Balanus.

1. **Sign-in:** one existing organizational identity provider, through OpenID
   Connect, establishes who the person is.
2. **Authority:** a recorded role assignment, with its authority basis,
   establishes why that person may act in a program role.
3. **Model access:** the deployment's configured model connection (ADR-021) makes
   AI calls with a service identity held by the server — a managed identity, an
   IAM role or a key in the deployment's secret store. Individual users hold no
   model credentials. (51b adds per-user OpenRouter keys as an option.)

These answer different questions — who is this, why may they act, and how does
the server reach the model — and none may substitute for another. Signing in is
not evidence that someone is a Program Owner, Principal, Policy Reviewer or other
governed role.

The application remains a single-organization, single-server system. This is not
general-purpose SaaS multi-tenancy.

## 2. Definitions

| Term | Definition |
|---|---|
| **Workbench identity** | The stable internal user identity bound to an identity-provider issuer and subject. Names and email addresses are attributes, not identity keys. |
| **Authority basis** | The documented source establishing why a Workbench identity may exercise a program role — for example a program charter, sponsor designation, ratified artifact or Principal delegation. |
| **Identity assurance** | How the Workbench knows who performed an action (ADR-023): `self_asserted` (typed in, before sign-in), `oidc_authenticated` (organizational sign-in); pre-cutover records are classified `legacy_self_asserted` by the migration in §10. |
| **Role assignment** | A program-specific record connecting a Workbench identity to a governed role and its authority basis. An administrator records a role assignment but does not create the underlying authority. |
| **Service model identity** | The credential the server uses for a model connection: a managed identity (Azure), an IAM role (AWS), or a key held in the deployment's secret store. Never visible to users. |
| **Producer** | The human accountable for producing or materially editing an artifact subject to an independence rule. Model authorship and the human operator who initiated or accepted model output are recorded separately. An ADR must fix the producer rule for each governed action. |
| **Break-glass access** | Exceptional, time-limited access to restricted content, supported by a recorded reason, approval or incident basis, and a security event. |

## 3. Problem

The current application is single-user:

- API endpoints are unauthenticated, and anyone who can reach the server can list
  and open every program, including `restricted/` content.
- A user types their name and selects a role when taking a governed action. Before
  ADR-023, some ratification artifacts marked that typed identity as verified.
- App-wide model choices (`overrides.json`) and run history are process-global.
- Decision-log identifiers are calculated from the current line count.

Interim mitigations already shipped (2026-11): each model call receives its own
program's settings rather than switching shared state; independence checks compare
only against the same program's runs; and changes to one program are serialized, so
decision numbers cannot collide within a single server process. These make one
instance safe for several people working on *different* programs. They do not
provide identity, authorization or restricted-store isolation, which this spec adds.

## 4. Product decision

### Recommended MVP

- Deploy one shared instance behind HTTPS, inside the organization's own network
  or cloud tenant.
- Use one organizational OpenID Connect provider for sign-in. Microsoft Entra ID
  is the reference configuration, as most agencies run it; Google Workspace, Okta
  or Login.gov are configured the same way. One provider per deployment.
- Permit access only to an administrator-maintained allowlist (optionally
  populated from an identity-provider group).
- Use issuer and subject — not name or email — as the external identity key.
- Give users program-specific memberships and role assignments with authority
  bases.
- Make model calls through the deployment's configured connection with a service
  model identity. Prefer managed identity or an IAM role, so no long-lived key exists.
- Preserve the governed artifact filesystem, adding a small SQLite control
  database for accounts, sessions, membership, roles, usage and security events.

### Explicitly rejected for the MVP

- Building Workbench passwords, password resets or multifactor authentication
  (the identity provider does these).
- Supporting multiple identity providers in one deployment.
- Deriving governed roles from identity-provider groups alone. Groups may control
  *access*; governed roles need an authority basis.
- Giving application administrators blanket access to restricted content.
- Treating role assignment as proof of the underlying governance authority.
- Exposing model credentials to users or the browser.

## 5. Goals

The MVP must:

- Let an allowlisted person sign in without a Workbench password.
- Bind governed actions to an authenticated, stable user identity.
- Bind governed roles to explicit authority bases.
- Enforce program membership and program-specific roles on the server.
- Enforce only the action-specific independence rules required by the governing
  specification, and keep the model-independence rules (G5, ADR-022).
- Preserve legitimate one-person-many-roles pilot operation where no independence
  rule applies.
- Control access to `restricted/` content inside the application, per user.
- Attribute model usage and cost to the user, program, task and run.
- Revoke sessions when an account is deactivated.
- Classify all pre-authentication decisions honestly without rewriting
  append-only history (ADR-023, §10).
- Make concurrent use safe across and within programs.

## 6. Non-goals

The MVP will not provide:

- Public registration or external customer accounts.
- General SaaS tenant isolation.
- SCIM provisioning or automatic directory synchronization.
- Multiple sign-in providers.
- Per-user model credentials or billing (see 51b).
- High availability, multiple regions or multiple application servers.
- A redesign of the governed artifact filesystem.
- Blanket separation of every role or governed action.
- Retroactive conversion of historical self-asserted decisions into
  authenticated decisions.

## 7. Identity, role authority and program membership

### 7.1 System Administrator

A small number of trusted administrators may:

- Allow or deactivate Workbench accounts.
- Record program membership.
- Record role assignments and their authority bases.
- Set per-user and per-program spending ceilings.
- View security events and model-connection status, never credential values.
- View restricted-store metadata, but not restricted content by default.

Administrators do not automatically acquire Program Owner, Principal, Policy
Reviewer or other program authority. Changing the installation's model
connections or the same-maker independence permission (ADR-022) is an
administrator action recorded as a security event.

### 7.2 Program Owner designation

The Program Owner exists before Purpose Statement ratification; ratification
cannot be the act that creates the role.

For a new program:

1. A sponsor, charter or equivalent program-creation basis identifies the initial
   Program Owner.
2. An administrator records that designation and its authority basis.
3. The Purpose Statement names the Program Owner in its roles block.
4. Ratification is permitted only when the authenticated ratifier matches the
   recorded designation.
5. A mismatch blocks ratification and requires a governed role correction or new
   authority basis.

### 7.3 Other governed roles

Every program role assignment records the user ID, program ID, role,
authority-basis type and reference, who recorded it, the effective time, and an
optional expiry or revocation time.

Principal and delegate assignments require an authority basis appropriate to the
power exercised. Authentication alone does not establish Principal legitimacy.

### 7.4 Program member

A member sees only programs to which they are assigned. Their permitted actions
derive from program roles: Program Owner, Scope Owner, Distillation Lead, Policy
Reviewer, Corpus Steward, and Principal or named delegate in redesign mode.

The server derives the user's name and roles from authenticated records. Client
requests are no longer authoritative when they submit `name` or `role`.

### 7.5 Restricted material

- Program members may read governed artifacts for assigned programs.
- Restricted content requires membership plus an explicit `restricted_reader`
  permission or a more specific consent rule.
- Administrators see restricted-store inventory, size, retention and integrity
  metadata — not content.
- Raw model archives receive the same protection as the sensitive inputs they
  contain.
- Break-glass access must be time-limited, justified and logged.
- The server operator's unavoidable filesystem access is documented as a residual
  risk, not represented as ordinary application authorization. (Operating-system
  file permissions cannot separate web users who share one application process;
  per-user control must be enforced by the application.)

## 8. Reviewer independence

One person may hold several roles in a pilot. Independence is enforced between
specified actions and producers, not by blanket role separation.

| Governed activity | MVP rule |
|---|---|
| P2.6 fidelity-sample adjudication | The adjudicating Policy Reviewer must differ from the human producer of the sampled distillation. At least one Policy Reviewer must be independent of the Distillation Lead. |
| P4.6 independent review | An ADR must define the relevant producer and required separation before this gate is automated. |
| Independent second census; effect classification | Model-independence rules (G5, ADR-022) remain; authentication does not replace them. |
| Ordinary refactor or redesign disposition | No additional two-person requirement unless the governing specification creates one. |
| Program Owner holding another role | Permitted unless a particular action pair requires separation. |
| AI-generated proposal | AI authorship alone does not create a second human. A person who materially edits or adopts authorship is recorded separately from the initiating operator. |

Until an ADR defines "producer" more precisely, the conservative rule treats the
Distillation Lead who initiated and accepted a distillation output as its
accountable human producer.

Where an action requires independence and only one person is available, the
workflow may run for demonstration, the affected gate is marked
`non_gating_demo_only`, the system may not represent the requirement as satisfied,
and the limitation appears in exports. A generic rule that "one account with two
roles never counts" must not be implemented.

## 9. Primary user journeys

### 9.1 First sign-in

1. The user selects "Sign in with your organization."
2. The identity provider authenticates the user.
3. Workbench validates issuer, audience, state, nonce and stable subject.
4. Workbench confirms the account is allowlisted and active.
5. Workbench creates a server-side session.
6. The user sees only assigned programs, or "No programs assigned."

### 9.2 Run an AI task

1. The server authenticates the request and verifies membership and permission.
2. It checks user and program budgets.
3. It makes the model call through the program's configured connection, using the
   service model identity, with the program's ratified model policy.
4. The provenance stamp records the initiating Workbench user ID and identity
   assurance, but no credential.
5. Usage and cost are recorded against the user, program, task and run.

### 9.3 Deactivate a user

Deactivation ends all sessions, prevents new sign-in, removes memberships and
role assignments, preserves an immutable identity tombstone so earlier decisions
remain attributable, and records a security event. Historical governed decisions
are never rewritten or anonymized.

## 10. Historical identity-assurance migration

Defined by ADR-023. At authentication cutover, for each existing program:

1. Calculate the hash and entry count of the decision log.
2. Create a typed `IdentityAssuranceMigration` artifact recording the cutover
   time and application version.
3. Classify every pre-cutover decision as `legacy_self_asserted`, whether or not
   it carries `identity_assurance: self_asserted`.
4. Identify artifacts containing `identity_verified: true` written before sign-in.
5. Append a migration decision explaining the classification.
6. Leave the original append-only entries unchanged.
7. Include the migration artifact in governed exports.
8. Render covered names as "self-asserted before sign-in."

Post-cutover decisions record the stable `actor_user_id`, the display name at the
time, the governed role exercised, `identity_assurance: oidc_authenticated`, the
authority-basis reference, and the session-authentication time. Authentication
proves identity, not substantive authority; the authority-basis reference remains
mandatory for role-gated actions.

## 11. Security requirements

### 11.1 Sessions

Opaque, random, server-side sessions rather than browser-stored tokens. The
session cookie is `Secure`, `HttpOnly`, `SameSite=Lax`, host-only with a `__Host-`
name, and non-persistent where practical. Sessions expire after 12 hours of
inactivity and seven days absolute. Role changes, deactivation and break-glass
access require recent authentication. State-changing requests require CSRF
protection; responses containing account or restricted metadata use
`Cache-Control: no-store`. See the
[OWASP Session Management Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html).

### 11.2 Model credentials

- Prefer credential-free service identity: Azure managed identity, an AWS IAM
  role, or a workload identity.
- Where a key is unavoidable, hold it in the deployment's secret store and inject
  it at start-up; never in `models.yaml` (already enforced), exports or backups.
- Never log authorization headers, return credentials through an API, or include
  them in stamps, artifacts or exports.
- Sensitive tasks keep failing closed unless the connection is attested
  zero-data-retention with a recorded basis (ADR-021) and reached over TLS.

### 11.3 Web security

Serve only over HTTPS; bind the application to localhost behind a reverse proxy;
permit only the configured hostname; no permissive CORS; a restrictive Content
Security Policy and framing policy; CSRF tokens; rate-limited sign-in endpoints;
redirect destinations checked against a fixed allowlist; one application
instance unless file mutation and job locking are redesigned; encrypted, tested
backups; timely host and dependency updates.

### 11.4 Independent security review

Before real restricted program material enters a shared instance, the
implementation is reviewed by someone who has shipped OIDC and server-side
session management, independent of the primary implementer, covering
authentication, authorization, session handling, CSRF, secret handling, backups,
deployment and deactivation. No critical or high finding may remain open; medium
findings need a documented disposition and owner; the outcome is recorded as a
release artifact. AI-assisted testing and general code review do not satisfy this
requirement by themselves.

## 12. Spending

- Program budgets (existing) remain, now enforced from the usage ledger.
- Administrators may set a monthly ceiling per user and per program.
- Costs on non-OpenRouter connections come from the configured price table
  (ADR-021); a budget is not enforceable for an unpriced model.
- Because exact cost is known only after a call completes, a ceiling prevents the
  next request rather than guaranteeing no overshoot. The organization's own cloud
  budget alerts are the financial backstop.

## 13. Data model

A small SQLite control database:

- `users`: stable ID, issuer and subject, email, display name, status, timestamps.
- `program_memberships`: user, program, status.
- `role_assignments`: user, program, role, authority basis, recorder, effective
  and revocation times.
- `restricted_permissions`: user, program, permission type, consent or authority
  basis, expiry.
- `sessions`: hashed session token, user, expiry, last activity, CSRF data.
- `usage_ledger`: user, program, task, run, connection, deployment, cost, tokens,
  timestamp.
- `security_events`: sign-in, sign-out, failed sign-in, membership and role
  changes, break-glass access, deactivation, connection and permission changes.
- `model_overrides`: user- and program-scoped model settings, replacing the global
  `overrides.json`.
- `identity_tombstones`: durable identity references for deactivated users.

No credential appears in any column.

## 14. Required application changes

**Authentication.** OIDC sign-in and callback endpoints; server-side session
middleware; every API endpoint protected except health, sign-in, callback and
static assets; CSRF protection and security headers.

**Authorization and authority.** Reusable membership, role, authority-basis and
restricted-access checks; client-asserted identity removed from governed actions;
authenticated identity must match the role assignment; Purpose Statement Program
Owner must match the designation; the independence matrix; program lists filtered
by membership.

**Model router.** Initiating user recorded on each stamp and in the usage ledger;
run history and diversity checks program-scoped (done, 2026-11); per-call program
settings (done, 2026-11).

**Storage and concurrency.** The control database alongside the unchanged
artifact files; mutations to each program serialized (done for one process,
2026-11); decision-log identifiers generated transactionally; atomic JSONL appends
and artifact replacement; identity-assurance migration artifacts.

**Governance contracts.** Before implementation, adopt ADRs covering: identity
provider and hosting; program membership and role-authority basis; initial Program
Owner designation; Principal and delegate authority; action-specific independence
and the definition of producer; restricted-store and break-glass access; account
deactivation. ADR-023 already covers identity assurance and the historical
migration. The decision-log schema adds actor identity, assurance and
authority-basis fields; provenance stamps add the initiating user.

## 15. Hosting

Hosting is chosen before implementation because it fixes callback URLs,
identity-provider configuration, secret storage, backups, network exposure and
where restricted data lives.

**Option A — the organization's own cloud tenant (recommended for agencies).**
A VM or container service in the agency's Azure (commercial or Government) or AWS
(commercial or GovCloud) account, reached through the agency's network or its
identity-aware proxy, using the same tenant's model connection and a managed
identity or IAM role. Advantages: data, models and identity stay in one tenant
under existing authorizations; no long-lived keys. Costs: the agency's cloud
team owns the deployment, and its authorization process (for example an ATO) may
apply.

**Option B — a private VM for a small team.** A small encrypted Linux VM reached
through a private overlay network, with HTTPS, a reverse proxy, encrypted backups
and a secret store. Suits teams without an organizational tenant (often with 51b).

**Option C — a public managed application platform.** Managed HTTPS and an easy
public URL, but a public attack surface and platform-dependent storage, backup and
logging controls. Only with an access proxy in front.

A workstation or office machine is acceptable only for a short, non-sensitive
pilot. The hosting choice and data region are recorded in an ADR.

## 16. Threat model

| Threat | Required mitigation |
|---|---|
| Role or name spoofing | Ignore client identity claims; derive identity and role server-side |
| Administrator invents authority | Mandatory authority basis; admin records but does not originate designation |
| Unauthorized program access | Membership check on every program route |
| Unauthorized restricted-content access | Separate restricted permission enforced in the application; no blanket admin read; break-glass logging |
| Session theft | HTTPS; secure cookie; idle and absolute expiry; revocation |
| CSRF | SameSite cookie plus CSRF token |
| Cross-program leakage in a shared process | Per-call program settings; program-scoped run history (done) |
| Concurrent writes corrupt records | Per-program serialization; transactional decision IDs; atomic appends |
| Model credential leakage | Service identity in place of keys; secret store; redaction; never returned or stamped |
| Sensitive text sent insecurely | Fail closed without attested ZDR or TLS (ADR-021) |
| Historical provenance appears verified | ADR-023 migration classifies legacy entries as self-asserted |
| Departed colleague retains access | Immediate deactivation and session revocation |
| Compromised running server | Accepted residual risk; minimize host access; rotate service credentials |

## 17. Acceptance criteria

**Authentication and authorization.** Every protected API returns `401` without a
valid session; a non-member cannot discover, read or change a program; a member
without the required role receives `403`; governed actions use the authenticated
account; Program Owner actions require a matching role assignment and authority
basis; an administrator cannot grant themselves program authority without an
external basis; a user may hold several roles; only action pairs in the
independence matrix require different users; a solo demonstration cannot satisfy
an independence gate and is labelled `non_gating_demo_only`.

**Restricted material.** Administrators cannot read restricted content by default;
break-glass requires recent authentication, reason, basis, expiry and logging; a
member without `restricted_reader` cannot obtain restricted content through any
endpoint, export or package.

**Historical assurance.** Every pre-cutover program has a validated migration
artifact recording the covered log's hash and count; existing entries remain
byte-for-byte unchanged; UI and exports distinguish legacy self-asserted actions
from authenticated ones; legacy `identity_verified: true` is not presented as
technically verified.

**Concurrency and usage.** Simultaneous mutations do not duplicate decision IDs or
corrupt artifacts; costs reconcile by user, program and run; budgets hold.

**Deployment.** Sensitive tasks still fail closed; no credential appears in logs,
responses, stamps, artifacts or exports; backup restoration has been tested; the
independent security review is complete with no open high or critical findings;
existing workflow and contract tests remain green.

## 18. Delivery plan and estimate

For one engineer familiar with the codebase:

1. Remaining ADRs, contracts and hosting decision — 2–4 days
2. OIDC sign-in, sessions, users and program membership — 4–6 days
3. Role authority, independence rules and restricted access — 3–5 days
4. Usage ledger, user attribution and transactional storage — 2–4 days
5. Security tests, migration, deployment and pilot fixes — 3–5 days

Estimated total: **14–24 engineering days**, roughly three to five calendar weeks
depending on identity-provider and hosting set-up, plus **2–4 specialist days** of
independent security review before real restricted material is used. 51b adds its
own estimate.

## 19. Rollout

Select hosting, region, identity provider and security reviewer first. Begin with
two pilot users and one non-sensitive program; run the identity-assurance migration
and inspect its rendering; verify attribution, role authority, restricted access
and offboarding; expand across several roles, exercising both an allowed
one-person-many-roles case and a prohibited independence case; complete the
security review; then add the remaining users. Keep the single-user configuration
only as a local development mode, never as a fallback in a shared instance.

## 20. Decisions required before implementation

1. Which identity provider, and which hosting option and region?
2. Is network-level access restriction (private network or identity-aware proxy)
   mandatory?
3. Who administers accounts and records program membership?
4. What sources are acceptable authority bases for each governed role?
5. Who designates the initial Program Owner, and who is Program Owner of the
   existing programs after cutover?
6. How is "producer" defined for P2.6 and P4.6 independence?
7. Which roles receive restricted-content access, and who may authorize
   break-glass?
8. How long are sessions, security events and inactive accounts retained?
9. Who performs the independent security review?
10. Is per-user OpenRouter billing (51b) needed at all for this deployment?
