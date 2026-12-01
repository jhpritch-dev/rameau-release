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
definitions — for credential shapes, private, carrier-grade-NAT and IPv6 unique-local
addresses, user home paths, UNC paths, email addresses, PEM private keys, `password=`-style
assignments with a literal value, and the words in `BIFROST_PRIVACY_TERMS`. On a match every
cloud tier is dropped and the request is served locally; with no local tier left the answer is
503 `EGRESS_HOLD_NO_LOCAL_TIER`. A message the scanner cannot read is held as `SCAN_ERROR`.

Documentation stand-ins do not hold: reserved example domains (`example.com`/`.org`/`.net`,
`.example`, `.test`, `.invalid`, `.localhost`), placeholder users in home-directory paths (`user`, `you`, `Public`),
masked values (`********`), templates (`${X}`, `{{x}}`, `{x}`, `<your-token>`), code
(`api_key=None`, `token = useToken()`, `password=os.environ[...]`, `cfg.secret`,
`access_token`), `git@host:` remotes, `==`-pinned versions, `sha256:`-labelled digests and a
shell's `pwd: /var/www`. Literal values hold even when they look like code (a dotted
password, or one that starts with `$`). Still held because they cannot be told
apart from private material: a four-part version without `==`, and container or cluster
addresses, which are private addresses.

**Where it applies.** The image: the cascade, and TWO_PASS (a held request never takes it). The
published source: the classifier cascade; a tier named directly by alias or `X-Tier-Override`
(a direct address to a cloud tier is rerouted to the band's local tiers; one to a local tier is
never moved onto a cloud tier, held or not); the tool-aware reroute; TWO_PASS (refused in the
router and again in the generator); PIPELINE and FANOUT (cloud stages and candidates are dropped
for a held request); AUTOPILOT, from `chat/completions` and `/autopilot/submit` (every cloud leg
of a held graph is refused, paid or free); and `/v1/messages`. A final check before dispatch
removes any cloud tier that reached a held cascade and logs it as a routing bug.

`X-Bifrost-Source` and `X-Bifrost-Egress` are caller-set and not authenticated: an exempt source
is a convenience for trusted callers on your own network, not a security boundary. The published
source also honours `X-Bifrost-Egress: cloud` on a direct `X-Tier-Override` to a cloud tier,
skipping the filter for that request. See the README section "Keeping private requests local".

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

- The image treats any non-`ollama` backend as cloud; the published source treats `3-*` and
  `escalation_only` tiers as cloud. An ollama backend on a remote host, or an ollama `:cloud`
  model, counts as local in the image.
- An unquoted literal password containing an underscore (`password=my_pass_1`) reads as a
  variable name and does not hold; quote it, or list it in `BIFROST_PRIVACY_TERMS`.

## Verification

This is the third release candidate. Two independent reviews ran against the earlier
candidates (PRs #26 and #27); every finding they raised is fixed or documented here, and PR #27's
description maps each one to its fix and test. Each new behaviour has a control test that must
come out the other way, and one matrix test drives every strategy × every way of addressing a
tier × with and without tools × held private prompt and `local` directive, asserting that no
cloud tier is ever dispatched — with a control leg proving the same rig does reach cloud when
nothing is held. A maintainer-only deny-list gate (`tools/scan_denylist.py`) runs in the
pre-push hook and in CI. The test suite refuses any connection to a local or LAN service, so it
cannot reach a real model server on the machine that runs it.
