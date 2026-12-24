# Security policy

## Reporting a vulnerability

Please report security issues through GitHub's private vulnerability reporting on this
repository (Security → Report a vulnerability). That channel is private and does not create
a public issue.

Please do not open a public issue for a suspected vulnerability, and please do not include a
working exploit against a third party's deployment.

Expect an acknowledgment within a week. This is a small project with one maintainer; a
realistic timeline is stated rather than an aspirational one.

## Supported versions

| version | supported |
|---|---|
| 1.2.x | yes |
| 1.1.x | no (upgrade to 1.2.x) |
| anything older (untagged `main` checkouts) | no |

v1.1.0 is the first tagged release. The most recent minor version is the only supported one.

## Scope

In scope:

- the routing layer, its classifier, its cache and its cascade logic
- the deployment artefacts in this repository, including the Compose stack
- any credential, key or internal address that has reached this repository (see below)

Out of scope:

- the model servers RAMEAU routes to; report those upstream
- the private deployment this release was derived from, which is not published
- denial of service achieved by sending a local model more work than its hardware can do

## If you find a credential in this repository

Report it through the private channel above. It would be a real finding and it would be
treated as one.

This repository is assembled from an allowlisted, credential-scrubbed subset of a private
archive, with three independent layers meant to stop that: the allowlist decides what is
copied at all, `.gitignore` blocks credential-shaped paths from being staged, and CI runs a
secret scan on each push and pull request. A credential reaching `main` means all three
failed, so the report is useful well beyond the single value.

Note also that rotation, not deletion, is the remediation for an exposed credential. A
commit that removes a value does not make the value safe — it only makes it harder to find.
Any report will be answered on that basis.

## Reporting a missed credential format

The privacy filter is best-effort pattern matching (README, "Keeping private requests local"). If it
lets a credential format through, open a **public issue** with a **synthetic** example -- a made-up
value in the real format, not a live key -- the surrounding text it appeared in (a config file, a
command), and whether the README's table claims that format. A format the table claims that gets
through is treated as a bug; an unclaimed one is added to the table or to its "Known misses" list.
For data that must not leave your machine, rely on `X-Bifrost-Egress: local` or an offline mode,
not on detection -- and for an offline mode that survives a restart, set `BIFROST_AIR_GAPPED=true` in the
environment (`POST /mode` is memory-only). Set `BIFROST_CONTROL_TOKEN`: without it `POST /mode`,
`POST /strategy`, `/review on|off` and (published source, with no admin key set) `POST /fleet/load` are closed (503) -- and so are the Arbiter's `POST /mode` and its
other writes (set the same token in the Arbiter's environment). `POST /webhook/github` needs
`GITHUB_WEBHOOK_SECRET` (503 when unset).

## What this project does not do

- It does not phone home. There is no telemetry endpoint. Langfuse trace export runs only when you set
  `LANGFUSE_HOST` and its keys, and not in an offline mode or under the air gap. The tool loop's
  breach alert posts to `HA_WEBHOOK_URL` only when you set it, and not offline. LangSmith /
  LangChain tracing (`langsmith` comes in with `langgraph`) uploads graph runs, prompts included, only when your
  environment sets `LANGSMITH_TRACING` / `LANGCHAIN_TRACING_V2` and an API key -- the router does not -- and
  not in an offline mode, under the air gap, or while a held graph run (`X-Bifrost-Egress: local`, or private
  material in the request) is in flight. Unset those variables if you do not want traces sent.
- It does not require an outbound network path in its offline deployment profile.
- It does not store request or response content beyond what its configured logging states.
