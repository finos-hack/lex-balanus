# Security policy

## Reporting a vulnerability

Please **do not** report security vulnerabilities in public GitHub issues,
discussions or pull requests.

Report them privately instead:

1. Use **Report a vulnerability** on this repository's **Security** tab
   (GitHub private vulnerability reporting), or
2. Email **security@finos.org**, copying the maintainers listed in
   [MAINTAINERS.md](MAINTAINERS.md).

Please include what you found, how to reproduce it, which version or commit you
used, and the impact you expect. We will acknowledge your report, keep you
informed while we work on it, and credit you in the fix if you wish. Please give
us reasonable time to fix the issue before disclosing it publicly. Commit
messages for security fixes will not describe the vulnerability before a fix is
released.

## What we especially want to hear about

Lex Balanus handles regulatory analysis and, in `restricted/`, interview
transcripts. Reports are especially valuable if they show a way to:

- read or export `restricted/` material that should stay local;
- send sensitive (interview) text to a model endpoint that is not attested
  zero-data-retention, or over an unencrypted connection;
- expose a model API key or credential, for example in logs, stamps or exports;
- record a decision under someone else's identity, or alter or remove an entry
  in a program's append-only decision log;
- run code from downloaded source documents or uploaded files.

The current release is single-user and has no sign-in by design (see
[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)); "anyone who can reach the app can open
every program" is a known limitation, not a vulnerability.

## Supported versions

While the project is in FINOS's Forming stage, only the latest commit on the
default branch is supported.

## Escalation (for maintainers)

Following FINOS guidance, maintainers escalate an actively exploited
vulnerability, or a severe incident in the project's own infrastructure, to
steward@linuxfoundation.org, in addition to security@finos.org. See FINOS's
[responsible disclosure guidance](https://community.finos.org/docs/governance/Software-Projects/cve-responsible-disclosure).
