# RAMEAU v1.1 — release notes

v1.1 is a point release. It adds one feature, keeping private requests on your own machine,
fixes a set of robustness problems in the router, and retires one cloud tier. **Read
"Upgrading from 1.0" before deploying over a v1.0 install**: three behaviours change with no
new configuration, and one of them moves COMPLEX traffic to a paid tier.

## Upgrading from 1.0

1. **COMPLEX requests now go to Claude (paid) in WORKSHOP, CLOUD_PLUS and CLOUD_ONLY.** In v1.0
   the image's COMPLEX cascade in those modes was `3-gemini` (Gemini 2.5 Flash). `3-gemini` is
   retired; the cascade is now `3-claude` (`claude-sonnet-4-5`), the tier FRONTIER already used,
   and the TWO_PASS reviewer for COMPLEX follows it. Cost per COMPLEX request rises.
   **A deployment with only a Gemini key fails every COMPLEX request in those modes.** Set
   `ANTHROPIC_API_KEY`, or restore Gemini: add a `T3_GEMINI` entry back to `TIER_BACKENDS` in
   `services/router/config.py` (`type: openai_compat`, `provider: gemini`,
   `model: gemini-2.5-flash`) and put `Tier.T3_GEMINI` back at the head of those COMPLEX cascades.
   It is still classed as cloud, so the privacy hold covers it.
2. **A held request never reaches a cloud tier.** A request carrying private material, or sent
   with `X-Bifrost-Egress: local`, is served locally or refused. In WORKSHOP the image's COMPLEX
   and FRONTIER cascades contain only `3-claude`, so a held request in those bands is answered
   **503 `EGRESS_HOLD_NO_LOCAL_TIER`** where v1.0 sent it to the cloud. To keep such callers
   working: add a local tier to those cascades, exempt the caller with
   `BIFROST_PRIVACY_EXEMPT_SOURCES`, or set `BIFROST_PRIVACY_FILTER=off`.
3. **TWO_PASS replies end with the backend's real `finish_reason`** instead of always `stop`.

Published source (`harness/router/`) only: a request that names a tier directly (model alias or
`X-Tier-Override`) no longer takes TWO_PASS; `bifrost-gemini` is no longer advertised (naming it
is a 400 `model_not_found`, and `X-Tier-Override: 3-gemini` a 400 `tier_retired`).

## New: private requests stay local

**The failure it addresses.** The router could send a prompt to a cloud tier in two ways: the
cascade for its band named one, or every local tier before it failed. A prompt containing a
password, a private address or a home-directory path could leave the machine without anyone
choosing that — after one local outage.

**What it does now.** Before dispatch the router scans every string in the request — every
message, nested tool results, tool-call arguments as a string or an object, and the tool
definitions — for private material: provider keys in current and legacy formats, credential
assignments (`DB_PASSWORD=...`, `OPENAI_API_KEY=...`, `client_secret: ...`), `Authorization`
headers, private key blocks (PEM and PGP), passwords in connection URLs, JWTs, private,
link-local, CGNAT and IPv6 unique-local addresses, hosts on private DNS suffixes (`.internal`,
`.local`, `.lan`, ...), user home paths, UNC paths, e-mail addresses, and the words in
`BIFROST_PRIVACY_TERMS`. On a match every cloud tier is dropped and the request is served
locally; with no local tier left the answer is **503 `EGRESS_HOLD_NO_LOCAL_TIER`** (the same
code on `/v1/chat/completions` and, in the published source, `/v1/messages`). A message the
scanner cannot read is held as `SCAN_ERROR`. `X-Bifrost-Egress: local` forces the hold; any value
other than exactly `cloud` counts as `local`.

The README section "Keeping private requests local" is the contract: a table of what the filter
catches, what it deliberately lets through (example domains, placeholders, templates, code), its
known misses and known false positives — every row backed by a test.

**Where it is guaranteed.** Only where a test drives it. The image: the cascade and TWO_PASS on
`/v1/chat/completions`. The published source: a matrix test over every strategy (INTERACTIVE,
TWO_PASS, PIPELINE, FANOUT, AUTOPILOT) × every way of addressing a tier (the classifier's cascade,
`X-Tier-Override` and model aliases to local and to cloud tiers, `/v1/messages`, and the A2A
endpoint) × with and without tools × held by content and by directive; plus `/autopilot/submit`,
AUTOPILOT legs including the leg tool loop, knowledge-base enrichment (the request is decided again
after KB text is added), and web search (never run for a held request). Streaming, `/v1/completions`,
slash commands and anything else not listed are **best effort**: they share the routing code, but
no test covers them.

**Masking, published source.** Every request the published source does send to a cloud tier has
its credentials masked first, with the same shape definitions the hold uses (`egress_shapes.py`) —
so a request let out by `X-Bifrost-Egress: cloud` on a direct address, an exempt source, or with the
filter off still does not carry a pasted `.env` in the clear. The image has no mask: with the filter
on, a credential holds the request instead.

`X-Bifrost-Source` and `X-Bifrost-Egress` are caller-set and not authenticated: an exempt source
is a convenience for trusted callers on your own network, not a security boundary. The published
source honours `X-Bifrost-Egress: cloud` on a request addressed directly to a cloud tier (by
`X-Tier-Override` or a model alias), skipping the filter for that request.

## New: thinking control for local reasoning models

A tier can declare `"thinking": True` or `"thinking": False` in `config.py`; a request can send
`"thinking": true` or `"thinking": false`. Requests with a thinking value use ollama's native
`/api/chat`, because the OpenAI-compatible endpoint ignores the setting. On that path a
list-of-parts `content` is converted to ollama's string-plus-images form, and `finish_reason`
is `length` or `stop`. Tiers that declare nothing and requests that send nothing take the v1.0
`/v1` path; no tier in the shipped `config.py` declares one. Model templates that ignore "off"
go in `BIFROST_THINK_OMIT_MODELS`; gpt-oss models never receive `think: false`.

## Fixes

- **Empty answers from reasoning models, with streaming only (native path).** An all-reasoning
  reply that stopped of its own accord now comes back as the answer with and without streaming,
  never when it was cut off by the token limit.
- **Truncated TWO_PASS answers looked complete.** TWO_PASS forwards the backend's real
  `finish_reason`, including when the cloud review fails and the draft was cut off.
- **A native stream that ended without a final line never finished.** If ollama's `/api/chat`
  stream closes without its `done` line, the router still sends a finish chunk (`stop`) and
  `[DONE]`.
- **A bookkeeping error re-ran a finished request.** A metrics failure after a tier had answered
  is now logged; the answer is delivered.
- **`/v1/models` could name the wrong model.** Descriptions read the tier's configured model.
- **A fresh install could not run the tests.** `langsmith` is pinned to a version that loads
  under the pinned `pydantic`.

## Changed

- **`3-gemini` retired** from the image's tier table and cascades, the published router's
  `fleet_config.json`, cascades, policy, alias and capability tables. The name is still classed
  as cloud if you add it back.
- **Version** is `1.1.0` everywhere: OpenAPI, `GET /` and Prometheus `bifrost_router_info`, in
  the image and the published source.

## Known differences and gaps

- **What counts as cloud.** The image treats any non-`ollama` backend as cloud. The published
  source treats a `3-*` tier, an `escalation_only` tier, or one whose `fleet_config.json` entry
  says `machine: "cloud"` (or a hosted backend `type`) as cloud. An ollama backend on a remote
  host, or an ollama `:cloud` model, counts as local in the image.
- **Filter misses, by design:** home-relative paths (`~/...`), paths under `/root/`, Windows paths
  outside `\Users\`, and an unquoted literal shaped like an identifier (`DB_PASSWORD=my_pass_1`).
  List such values in `BIFROST_PRIVACY_TERMS` if they matter to you.
- **Filter false positives:** an address on a domain it cannot tell from a real one
  (`foo@bar.baz`), a four-part version without `==`, and container or cluster addresses.
- **Best effort, untested:** the hold on streaming responses, `/v1/completions`, slash commands and
  any path not listed under "Where it is guaranteed".

## Verification

This is the fourth release candidate. Three independent reviews ran against the earlier
candidates (PR #26, and PR #27 twice); every finding they raised is fixed or documented here, and
PR #27's description maps each one to its fix and test. Each new behaviour has a control test that
must come out the other way. The matrix test drives every strategy × every way of addressing a
tier (now including the A2A endpoint) × with and without tools × held private prompt and `local`
directive, asserting that no cloud tier is ever dispatched, with a control leg proving the same rig
does reach cloud when nothing is held. A pasted `.env` of twenty lines is tested both ways: held,
and — when let out by an explicit override — masked, value by value, at the real dispatch point.
A maintainer-only deny-list gate (`tools/scan_denylist.py`) runs in the pre-push hook and in CI.
The test suite refuses any connection to a local or LAN service, so it cannot reach a real model
server on the machine that runs it.
