# RAMEAU v1.1.0 — release notes

**v1.1.0 is the first tagged release.** There was no tagged 1.0: "v1.0" below means the untagged
`main` before this release, and "v0.1" in RELEASE-SCOPE.md names the scope the source landed
under. This release adds one feature, keeping private requests on your own machine, fixes a set of
robustness problems in the router, and retires one cloud tier. **If you deployed an earlier
checkout of `main`, read "Upgrading" first**: four behaviours change with no new configuration,
and one of them moves COMPLEX traffic to a paid tier.

## Upgrading from an untagged `main` checkout (pre-1.1)

1. **COMPLEX requests now go to Claude (paid) in WORKSHOP, CLOUD_PLUS and CLOUD_ONLY.** In v1.0
   the image's COMPLEX cascade in those modes was `3-gemini` (Gemini 2.5 Flash). `3-gemini` is
   retired; the cascade is now `3-claude` (`claude-sonnet-4-5`), the tier FRONTIER already used,
   and the TWO_PASS reviewer for COMPLEX follows it. Cost per COMPLEX request rises.
   **A deployment with only a Gemini key fails the COMPLEX requests in those modes.** Set
   `ANTHROPIC_API_KEY`, or restore Gemini: add a `T3_GEMINI` entry back to `TIER_BACKENDS` in
   `services/router/config.py` (`type: openai_compat`, `provider: gemini`,
   `model: gemini-2.5-flash`) and put `Tier.T3_GEMINI` back at the head of those COMPLEX cascades.
   It is still classed as cloud, so the privacy hold covers it.
2. **A held request is not sent to a cloud tier** on the tested paths. A request the filter holds, or
   sent with `X-Bifrost-Egress: local`, is served locally or refused. In WORKSHOP the image's COMPLEX
   and FRONTIER cascades contain only `3-claude`, so a held request in those bands is answered
   **503 `EGRESS_HOLD_NO_LOCAL_TIER`** where v1.0 sent it to the cloud. To keep such callers
   working: add a local tier to those cascades, exempt the caller with
   `BIFROST_PRIVACY_EXEMPT_SOURCES`, or set `BIFROST_PRIVACY_FILTER=off`.
3. **TWO_PASS replies end with the backend's real `finish_reason`** instead of a fixed `stop`.
4. **A credential the patterns recognise is refused at the cloud boundary** — the leak check, on by
   default. In the image this covers exempt sources and `BIFROST_PRIVACY_FILTER=off` too; in the
   published source recognised credentials are masked and anything recognised that is left is
   refused. It is detection, not a guarantee (see "What is guaranteed" below). `BIFROST_EGRESS_LEAK_ENFORCE=0` logs instead (a payload
   nested too deep to read is refused with the leak check on or off, in both trees). Credential detection reads values, not
   code: `await getToken()`, `response.token`, `${{ secrets.X }}`, `$(openssl rand ...)` and bare
   checksums do not count -- a 114-snippet corpus of ordinary developer text must pass untouched.

Published source (`harness/router/`) only:

- **The COMPLEX TWO_PASS reviewer moves from Gemini to Claude (paid)** (`review_prompts.py`), and
  the `CLOUD_PLUS` / `CLOUD_ONLY` COMPLEX cascades lose `3-gemini` and begin with `3-synthesis`. A
  source deployment that relied on Gemini for COMPLEX reviews needs `ANTHROPIC_API_KEY`, or
  `3-gemini` restored in `fleet_config.json`, `config.py` and `review_prompts.py`.
- A request that names a tier directly (model alias or `X-Tier-Override`) no longer takes
  TWO_PASS.
- `bifrost-gemini` is no longer advertised (naming it is a 400 `model_not_found`, and
  `X-Tier-Override: 3-gemini` a 400 `tier_retired`).

## New: private requests stay local

**What is guaranteed, and what is detection.**
1. **The guarantee is the `X-Bifrost-Egress: local` directive and the offline modes**
   (`WORKSHOP_OFFLINE` in both trees, `JARVIS_OFFLINE` and `BIFROST_AIR_GAPPED=true` in the published
   source): a request held by the directive, or any request in an offline mode, has no cloud tier on the
   tested paths, whatever it contains; `/ap` and `/autopilot` in chat carry the request's hold, and no
   LangSmith / LangChain trace is uploaded while a held graph run is in flight. An
   offline mode or air-gap also means **no outbound web request on any path**: no web search
   enrichment, `content_fetch`, `/search`, `/fetch` or tool-loop `web_search`, no GitHub webhook PR fetch
   or comment and no Langfuse trace export, no Home Assistant breach webhook, no LangSmith /
   LangChain trace upload even when the operator's environment turns tracing on, and the image's
   TWO_PASS never runs its cloud review. A transport-level guard in both trees refuses an offline TCP
   connection or name lookup made through Python's `socket` module or asyncio's own loops to any host other
   than loopback and the configured local hosts, whichever client makes it; the configured search engine is
   refused even on loopback. The README lists every outbound client and what an offline mode does with it. `POST /mode` is memory-only; **`BIFROST_AIR_GAPPED=true` in the
   environment is the durable switch** and the recommended one. The Arbiter follower never moves the
   published source out of an offline mode, whoever set it. `POST /mode`, `POST /strategy` and
   `/review on|off` need `X-Bifrost-Control` = `BIFROST_CONTROL_TOKEN` in both trees (503 when unset, 401
   when wrong), and so do the Arbiter's `POST /mode` and its other writes. The published source's
   `POST /fleet/load` needs the token too when no `BIFROST_API_KEY_ADMIN` is set, and the admin key when one is.
   `POST /webhook/github` requires `GITHUB_WEBHOOK_SECRET` (503 when unset). `POST /airgap` ON stays
   open by design -- the safe direction, latched until restart.
2. **The privacy filter is best-effort pattern matching**, with a published table of what it catches and a
   list of known misses. It cannot promise to recognise every credential format. The mask in the published
   source is best-effort too, and fails closed: a quoted, escaped, prefixed or truncated value is masked to the
   end of its line, and value text left glued to a placeholder is refused, not sent.
3. **The leak check is a second detection layer, not a guarantee.**
Use the directive or an offline mode for data that must never leave. Report a missed format as
SECURITY.md describes.

**The failure it addresses.** The router could send a prompt to a cloud tier in two ways: the
cascade for its band named one, or each local tier before it failed. A prompt containing a
password, a private address or a home-directory path could leave the machine without anyone
choosing that — after one local outage.

**What it does now.** Before dispatch the router scans each string in the request — each
message, nested tool results, tool-call arguments as a string or an object, and the tool
definitions — for private material: provider keys in current and legacy formats, credential
assignments (`DB_PASSWORD=...`, `OPENAI_API_KEY=...`, `client_secret: ...`), `Authorization`
headers, private key blocks (PEM and PGP), passwords in connection URLs, JWTs, private,
link-local, CGNAT and IPv6 unique-local addresses, hosts on private DNS suffixes (`.internal`,
`.local`, `.lan`, ...), user home paths, UNC paths, e-mail addresses, and the words in
`BIFROST_PRIVACY_TERMS`. Credential assignments include camelCase and glued keys
(`clientSecret`, `PGPASSWORD`), PHP/Ruby hashes, long command-line flags (`--password X`) and short
literals (`password=admin`). On a match the cloud tiers are dropped and the request is served
locally; with no local tier left the answer is **503 `EGRESS_HOLD_NO_LOCAL_TIER`** (the same
code on `/v1/chat/completions` and, in the published source, `/v1/messages`). A message the
scanner cannot read is held as `SCAN_ERROR`. `X-Bifrost-Egress: local` forces the hold; any value
other than exactly `cloud` counts as `local` -- including an empty value or an empty item (`cloud,`)
-- and each field of a repeated header is read.

**Text inside another string.** A string holding a JSON object or array (a tool call's
`arguments`) is decoded and scanned, and masked through its decoded structure; a literal `\n`, `\t` or
`\r` is a line break for credential assignments, Dockerfile `ENV`, PHP `define` and `Authorization`. The
hold, the mask and the leak check read one canonical set of views (line endings normalised, each escape level
decoded, each line without its decoration -- `cat -n` numbering, a diff's `+`, a `> ` quote, a `docker build`
step -- and HTML character references and percent-encoding decoded, all mapped back to the original), and a
cleanly quoted value is masked to its closing quote while any other value is masked to the end of its line.
Also: `Authorization` written as a JSON key, a dict, a subscript or a `Header.Set` call; a base64 private
key (kubeconfig `client-key-data`); a Slack webhook URL; an AWS secret behind its console label; and type
annotations (`password: SecretStr`, `apiKey: ApiKey;`) no longer hold. The image's TWO_PASS review answers
the same leak check as the other cloud dispatches, at review time. `/autopilot/submit` decides the hold on
the body's `prompt` and `system` as well as its messages.

**The leak check.** Separately from the filter, the router refuses to send a cloud tier a payload that
still carries a credential the patterns recognise: it is decided before routing (held, `hold: leak`) and checked again at
the dispatch point. On by default; `BIFROST_EGRESS_LEAK_ENFORCE=0` turns refusal into a log line,
except for a payload nested more than 32 levels deep, which is refused as `SCAN_ERROR` either way.

The README section "Keeping private requests local" is the contract: a table of what the filter
catches, what it deliberately lets through (example domains, placeholders, templates, code), its
known misses and known false positives — each row backed by a test.

**Where the hold is tested.** Only where a test drives it. The image: the cascade and TWO_PASS on
`/v1/chat/completions`. The published source: a matrix test over each strategy (INTERACTIVE,
TWO_PASS, PIPELINE, FANOUT, AUTOPILOT) × each way of addressing a tier (the classifier's cascade,
`X-Tier-Override` and model aliases to local and to cloud tiers, `/v1/messages`, and the A2A
endpoint) × with and without tools × held by content and by directive; plus `/autopilot/submit`,
AUTOPILOT legs including the leg tool loop, knowledge-base enrichment (the request is decided again
after KB text is added), web search (not run for a held request — neither the enrichment search
nor the tool loop's `web_search` tool), the leak check on chat, `/v1/messages`, the TWO_PASS review
and AUTOPILOT legs, and repeated `X-Bifrost-Egress` fields. Streaming, `/v1/completions`,
slash commands other than `/ap` and `/autopilot` (tested) and anything else not listed are **best effort**: they share the routing code, but
no test covers them.

**Masking, published source.** Each request the published source does send to a cloud tier has
its credentials masked first, with the same shape definitions the hold uses (`egress_shapes.py`),
in each string the hold reads (content of any shape, nested tool results, tool-call arguments as a
string or an object, message `name`, tool definitions) — so a request let out by
`X-Bifrost-Egress: cloud` on a direct address, an exempt source, or with the filter off does not carry
a pasted `.env` the patterns recognise in the clear, and the leak check refuses any recognised
credential the mask missed. Shapes are decided against the original text, and JSON object pairs
(`{"password": "..."}`, tool arguments, `tool_use` inputs, schema defaults) are read as pairs. The
image has no mask: a credential holds the request instead.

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
go in `BIFROST_THINK_OMIT_MODELS`; gpt-oss models do not receive `think: false`.

## Fixes

- **A credential with brackets in it escaped the privacy filter.** `DB_PASSWORD=Winter(2026)Qz9v...` was read as a
  call and left unmasked, and `credential_kinds` was empty. After a closing bracket the value reads as code only if
  it ends there or is followed by whitespace or code (a `.` and a member name such as `.strip()` or `.json`, a `,` `;` or `:`
  before whitespace or the end, a chained `(` or `[`); anything else glued on (a letter, digit, `_`, `$`, `-`, `=`,
  `+`, or a `.` `,` `;` `:` followed by a credential-shaped tail such as `Winter(2026).Qz9vN2pLk9Rt4WmB`) is the
  credential, so it is held and masked. rc16 and rc17 each closed one character of this family; rc18 decides all
  cells of the matrix (README, Known misses) and pins it (`test_rc16_agy_fixes`, `test_rc17_agy_fixes`,
  `test_rc18_closer_matrix`, `test_rc19_closer_chain`). rc19 closes what the rc18 review found: a chained `(` or `[` is
  read to its own closer and what follows that closer is decided by the same rows (`Winter(2026)(>)Qz9v...`,
  `Winter(2026)[>]Qz9v...`), and a chained bracket left open in the value (`Winter(2026)(x`) is the credential. `?.` and a
  member name read like `.` and a member name, and a `?` glued to a credential is held and masked. Three classes are
  left as code that a password could also take, documented as known misses: A, a value that ends at its closing
  bracket, followed by whitespace or by punctuation without an ASCII letter or digit (`. , ; : ? ?; ?.` and the rest);
  B, a chained `(` or `[` that closes with short or word-like contents; and C, a letters-only member-shaped word after
  `.` or `?.` (`Winter(2026).summer`, `Winter(2026)?.summer`).
- **A PEM key body leaked from a diff when a removed line came before an added one.** A diff `+`/`-` marker was not
  stripped when the line's content began with `+` or `-` (a base64 line may start with `+`), or on a removed
  `------BEGIN` line, so a truncated key body went out. The marker is now stripped there; `---`/`+++` file headers and
  `-----BEGIN` lines are left alone.
- **Offline, the deny list was bypassed by a service-name port or by a resolved address.** `denied()` compared the
  port as given (`"http"` was not a number, so nothing was denied) and the host as given (the address a deny-listed
  name had resolved to was a different string). It now reads the port as a number and judges the addresses a
  deny-listed host resolved to through the guard. Both reached the socket at :80 before. An allowed endpoint that
  shares an address and port with a denied name is refused as well. A name's resolved addresses accumulate across
  lookups (a v4 lookup followed by a v6 lookup keeps both), at most 64 per name, the most recent kept (a host of a current deny entry is neither capped nor evicted) (`test_rc17_agy_fixes`). Limits are in the README's transport-guard row.
- **AUTOPILOT: a leg still running after its wave timed out kept running without the `local` hold.** The hold
  was released when the graph returned, but a wave timeout shuts its executor down without waiting, so a late
  leg's next escalation could reach a free cloud tier unrefused. The hold now lasts until the last leg of the
  graph finishes or is cancelled (`test_rc14_n1_late_leg_after_hold_release`). A leg is counted only once its
  spec is built and it is submitted, so a leg that fails to start cannot keep the graph held; and a second hold
  on the same graph id is counted, so an earlier run's last late leg cannot drop it
  (`test_rc15_n1_review_fixes`).
- **Offline, a `*.localhost` name with a service-name port answered port 0.** `getaddrinfo("x.localhost",
  "http")` now gives the service's port from the local services database, still without the resolver.
- **`POST /fleet/load` (published source) answered any caller when no admin key was configured.** It loads a
  model and rewrites `fleet_config.json`; it now needs `X-Bifrost-Control` in that case (503 when no token is
  set). The portal's model-load button sends neither header, so it is refused until one is configured.
- **Empty answers from reasoning models, with streaming only (native path).** An all-reasoning
  reply that stopped of its own accord now comes back as the answer with and without streaming,
  and not when it was cut off by the token limit.
- **Truncated TWO_PASS answers looked complete.** TWO_PASS forwards the backend's real
  `finish_reason`, including when the cloud review fails and the draft was cut off.
- **A native stream that ended without a final line did not finish.** If ollama's `/api/chat`
  stream closes without its `done` line, the router still sends a finish chunk (`stop`) and
  `[DONE]`.
- **A bookkeeping error re-ran a finished request.** A metrics failure after a tier had answered
  is now logged; the answer is delivered.
- **`/v1/models` could name the wrong model.** Descriptions read the tier's configured model.
- **A fresh install could not run the tests.** `langsmith` is pinned to a version that loads
  under the pinned `pydantic`.
- **The image answered 500 to any message whose content was a list of parts** (the OpenAI
  multimodal form): the slash-command check called `startswith` on the list. Its text parts are
  now read.

## Changed

- **`3-gemini` retired** from the image's tier table and cascades, the published router's
  `fleet_config.json`, cascades, policy, alias and capability tables. The name is still classed
  as cloud if you add it back.
- **Version** is `1.1.0` everywhere: OpenAPI, `GET /` and Prometheus `bifrost_router_info`, in
  the image and the published source, and the published source's A2A agent card and Anthropic
  adapter (one constant per tree: `ROUTER_VERSION`).
- **A held request with tools and no tool-capable local tier** answers with the hold's own 503
  (`EGRESS_HOLD_NO_LOCAL_TIER`), not `no_tool_capable_tier`.

## Known differences and gaps

- **What counts as cloud.** The image treats any non-`ollama` backend as cloud. The published
  source treats a `3-*` tier, an `escalation_only` tier, or one whose `fleet_config.json` entry
  says `machine: "cloud"` (or a hosted backend `type`) as cloud. An ollama backend on a remote
  host, or an ollama `:cloud` model, counts as local in the image.
- **Filter misses, by design:** home-relative paths (`~/...`), paths under `/root/`, Windows paths
  outside `\Users\`, an unquoted literal shaped like an identifier (`DB_PASSWORD=my_pass_1`), a hex
  key with no credential word in the 64 characters before it on its line, a provider key written with a zero-width or
  full-width character inside it, a connection-URL password containing `/`, a short flag
  (`mysql -p...`), a credential in a sentence with no assignment, a YAML block scalar
  (`password: |`), PowerShell `ConvertTo-SecureString "..."`, a Java-style setter, a Python tuple, a
  `Cookie:` header, a non-base64 Docker `"auth"`, a credential split across two content parts,
  `.netrc` lines with no `machine` line, a CSV or markdown-table column, a YAML anchor value,
  `redis-cli -a` and an htpasswd bcrypt line, an unquoted CamelCase pair after `:` (`password: CorrectHorse`,
  read as a type annotation), Terraform's `variable "..." { default = "..." }`, `gh secret set NAME --body "..."`,
  an unquoted value with a space in it after `:` (`password: two words`), a JWT cut off inside its payload, a
  literal after a reference in a fallback (`process.env.API_KEY || "..."`, `?? "..."`), an unquoted value
  followed by a remark (`password = value (old)`), and line numbering other than `cat -n` and the Read tool's
  arrow, a Kubernetes container env entry (`- name:` / `value:`), Windows `setx NAME value` and a .NET
  `<add key="password" value="..."/>` element, and a bracketed unquoted value that ends at its closing bracket, with at most punctuation after it (`password=Winter(2026)`, `password=Winter(2026)?;`), or with a closed bracket straight after it (`password=Winter(2026)(x)`, `password=Pw(1)[ab]`: read as a chained call or subscript), or with a member name after `.` or `?.` (`password=Winter(2026).summer`). The README's "Known misses" is the full list, each pinned by a test. List such values in
  `BIFROST_PRIVACY_TERMS` if they matter to you.
- **Filter false positives:** an address on a domain it cannot tell from a real one
  (`foo@bar.baz`), a four-part version without an operator or `v`, container or cluster addresses,
  and a pagination cursor named like a token (`nextPageToken`).
- **Best effort, untested:** the hold on streaming responses, `/v1/completions`, slash commands other than `/ap` / `/autopilot` and
  the paths not listed under "Where the hold is tested".

## Verification

Each finding of the independent reviews of this release is fixed or documented. Each new behaviour has a
control test that must come out the other way. The matrix test drives each strategy × each way of addressing a
tier (including the A2A endpoint) × with and without tools × held private prompt and `local` directive,
asserting that no cloud tier is dispatched, with a control leg proving the same rig does reach cloud when
nothing is held. A pasted `.env` of twenty lines is tested both ways: held, and -- when let out by an explicit
override -- masked, value by value, at the real dispatch point.

Credential detection is held to a false-positive budget -- several corpora of ordinary developer text, written
by independent reviewers, that must pass with no hold, no mask change and no refusal -- and to their sets of
realistic leaks, each tested in many contexts (plain, code fences, CRLF, escaped and double-escaped JSON,
tool-call arguments, logs, truncated files) on the default path and under each documented override. The
detection tests are generated: 132 claims parsed from the README's table, each in 19 contexts, held on the
default path and checked under each documented override with the leak check on and off, with a coverage test
that fails on a context, claim or override that is defined and not used; plus a value fuzz over the full
printable set in five syntaxes. A payload nested deeper than the scanners read is refused, tested from depth 28
to 40 under each override.

A transport guard test runs with offline forced and records the connections the code attempts.
`tools/check_claims.py` (CI) fails when a sentence that makes a guarantee -- one with an absolute word, or one
that says what does or does not leave the machine -- is not registered with a test. A maintainer-only deny-list
gate (`tools/scan_denylist.py`) runs in the pre-push hook and in CI. The test suite refuses any connection to a
local or LAN service, so it does not reach a real model server on the machine that runs it.
