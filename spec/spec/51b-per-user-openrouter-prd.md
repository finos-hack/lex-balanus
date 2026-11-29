# 51b — Optional per-user OpenRouter credentials

| | |
|---|---|
| **Status** | Draft 0.3 — candidate, not commitment |
| **Date** | 2026-11-21 (split from spec 51 draft 0.2 of 2026-07-21) |
| **Scope** | Optional extension to spec 51 for groups without their own model tenant |
| **Requires** | Spec 51 (sign-in, roles, sessions, control database) implemented first |
| **Governance** | Requires an ADR covering credential custody, run handoff and billing attribution |

## 1. Summary

Spec 51 makes model calls through the deployment's own connection with a service
identity. Some groups — a small team of colleagues with no shared cloud tenant —
would rather each person fund their own AI work. This extension lets each signed-in
user connect a dedicated, limited key from their own OpenRouter account through
OpenRouter's PKCE flow, and uses the initiating user's key for their model calls.

It is optional and off by default. Organizations using Azure, AWS, a self-hosted
server, or one organizational OpenRouter key do not need it.

OpenRouter authorization answers "which account pays for this model request?" It
is never evidence of identity or governed authority; spec 51 answers those.

## 2. Definitions

| Term | Definition |
|---|---|
| **OpenRouter credential** | A dedicated user-controlled API key provisioned through OpenRouter's PKCE flow and stored by the Workbench in encrypted form. |
| **Run segment** | A span of AI work funded by one credential. |
| **Run handoff** | An explicit transfer of paused AI work to another authorized user, creating a new run segment and billing source without silently changing the credential of an existing segment. |

## 2a. When enabled

- The OpenRouter connection resolves the initiating user's credential for each
  request. No shared application-wide fallback key is used.
- Users without a connected credential may read authorized material and take
  human-only actions, but cannot start AI work.
- Other connections (spec 51 service identity) may coexist; a deployment chooses
  per connection whether it is per-user or service-funded.

Rejected: asking users to paste raw keys into a form; storing keys in browser
storage; a shared key for all users; accepting OpenRouter Management or
provisioning keys; using OpenRouter authorization as sign-in; silently switching
an AI job to another user's credential.

## 3. Journeys

### 3.1 Connect OpenRouter

1. A signed-in user selects "Connect OpenRouter."
2. The server creates a short-lived, one-use PKCE transaction bound to that user
   and session.
3. The browser is redirected to OpenRouter with an S256 code challenge and fixed
   callback URL.
4. OpenRouter authenticates the user and returns an authorization code.
5. The server exchanges the code using the stored verifier.
6. The server validates the key with OpenRouter's current-key endpoint and rejects
   management or provisioning keys.
7. The server encrypts the key and stores only safe metadata beside it.
8. The UI shows status, a masked label, limit, remaining credit, reset policy and
   expiry — never the key.

See [OpenRouter OAuth PKCE](https://openrouter.ai/docs/guides/overview/auth/oauth)
and the [current-key API](https://openrouter.ai/docs/api/api-reference/api-keys/get-current-key).

### 3.2 Run an AI task

As spec 51 §9.2, except that the server loads and decrypts the initiating user's
active credential for the call, releases it immediately afterwards, and records the
credential-record ID (never a secret or reconstructable fingerprint) and run
segment on the stamp.

### 3.3 Resume a paused run with another user's key

1. A job pauses because its credential is invalid, expired, disconnected or out of
   funds; the UI reports completed items and the exact stopping point.
2. Another authorized member selects "Resume with my OpenRouter account."
3. The server creates a new run segment owned by that user; completed items are
   not re-run unless requested.
4. The handoff records both user IDs, reason, timestamps, previous and new
   segments, and budget state.

The system never changes credentials silently within a run segment.

### 3.4 Replace or disconnect a key

Replacing repeats the full authorization and validation flow; the new ciphertext
is committed before the old is deleted. Disconnecting deletes the local ciphertext
at once, disables new AI work for that user, pauses their queued work and records a
security event. Because the Workbench holds no Management key, remote revocation
stays the user's job in OpenRouter; the screen says so and links there.

### 3.5 Deactivation

In addition to spec 51 §9.3: delete the user's stored ciphertext, pause their
queued AI work, and remind the administrator and user to revoke the remote key.

## 4. Security requirements

**Credential encryption.** Each key is encrypted with authenticated encryption
such as AES-256-GCM, with a unique random nonce and the user and credential-record
IDs bound as additional authenticated data. Ciphertext, nonce, algorithm version
and key version live in the control database; the master key lives outside the
database, exports, source control, `.env` and backups (an operating-system
keychain or deployment secret store), with rotation supported from the first
release. See the
[OWASP Cryptographic Storage Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Cryptographic_Storage_Cheat_Sheet.html).
Encryption at rest does not protect keys after full compromise of the running
server; that is an accepted residual risk.

**Secret handling.** Never log authorization headers or OpenRouter exchange
responses; disable request-body logging on credential callbacks; never return a
saved key; keep credential records outside program directories; redact
OpenRouter-shaped secrets from logs; prevent administrators retrieving ciphertext
through the application.

**Privacy.** The Workbench's no-training and ZDR rules apply and cannot be weakened
by a user's OpenRouter settings; sensitive tasks still send per-request ZDR
requirements. See OpenRouter's
[data-collection policy](https://openrouter.ai/docs/guides/privacy/data-collection)
and [ZDR documentation](https://openrouter.ai/docs/guides/features/zdr).

## 5. Spending

Two layers: each connected key must have a finite OpenRouter credit limit (the
financial backstop), and administrators set Workbench ceilings per user and
program (spec 51 §12). AI work is blocked when the key has no finite limit or
exceeds the administrator maximum, is invalid, expired, disabled or out of credit,
or a ceiling is reached. Program budget and billing source stay distinct: a
handoff may change who pays, not the program budget, and every segment's cost
remains attributable to its funding user.

## 6. Data model additions

- `openrouter_credentials`: user, ciphertext, nonce, encryption-key version,
  OpenRouter user ID, safe key metadata, status, timestamps.
- `oauth_transactions`: one-use PKCE transaction, user and session binding,
  verifier, expiry, consumed time.
- `run_segments`: initiating user, credential record, program, state, predecessor
  segment, handoff reason.
- `usage_ledger` gains the run segment and credential record.

No plaintext secret appears in any column.

## 7. Required application changes

Request-scoped credential resolution on the OpenRouter connection; run segments and
explicit handoff; no fallback to another user's credential; credential connection,
replacement, test and disconnection endpoints; provenance stamps gain the
credential-record and segment IDs.

## 8. Threat model additions

| Threat | Mitigation |
|---|---|
| Stolen database | Authenticated encryption; master key stored separately |
| Cross-user key use | Request-scoped credential resolution; concurrency tests |
| OAuth callback interception or replay | PKCE S256; short-lived one-use transaction bound to the session |
| XSS exposing credentials | Key never returned to the browser; CSP; HttpOnly session cookie |
| Unbounded personal spending | Dedicated limited key plus Workbench ceilings |
| Program stalls when a key fails | Pause and explicit, logged handoff to a new segment |

## 9. Acceptance criteria

Two simultaneous mocked model calls from different users use different
credentials; no secret appears in logs, responses, stamps, artifacts, exports, git
or plaintext database searches; a copied database cannot decrypt credentials
without the master key; PKCE replay, expired transactions and callbacks bound to
another session fail; invalid, management, provisioning, expired and over-limit
keys are rejected; disconnecting prevents further AI work; a background job never
changes credentials silently; a failed credential pauses at a deterministic
boundary and another user can resume in a new segment; costs reconcile by user,
program, run and segment.

## 10. Estimate

After spec 51: encrypted credential connection and request-scoped routing, 4–6
days; run segments and handoff, 2–3 days; security tests, 1–2 days. The spec 51
security review is extended to cover OAuth transaction binding and credential
encryption.

## 11. Decisions required

1. Is per-user billing wanted for this deployment, or is one organizational key or
   tenant simpler?
2. What maximum key limit and monthly Workbench ceiling apply?
3. Will remote OpenRouter revocation remain a documented manual step?
