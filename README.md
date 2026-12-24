# RAMEAU

A tier-routing layer for local language models. RAMEAU puts an OpenAI-compatible endpoint
in front of several locally hosted models of different sizes, classifies each incoming
request, and routes it to the smallest tier that can answer it -- falling through a cascade
when a tier is unavailable.

**Status: v1.2.0 follows v1.1.0, the first tagged release.** There was no tagged 1.0: "v1.0" in these
documents means the untagged `main` before v1.1, and "v0.1" names the assembly scope in
RELEASE-SCOPE.md that the source landed under. Three build contexts exist --
`services/router/` (32 tracked files, 21 of them outside its test directory, which is
dockerignored), `services/portal/` (28) and `services/shell-mcp/` (2) -- alongside the test
harness under `harness/`. See [RELEASE-SCOPE.md](RELEASE-SCOPE.md) for what that scope does
and does not contain, and why the repository was assembled in this order, and
[RELEASE-NOTES-v1.1.md](RELEASE-NOTES-v1.1.md) for what v1.1.0 adds and changes and
[RELEASE-NOTES-v1.2.md](RELEASE-NOTES-v1.2.md) for v1.2.0.

**All three images build.** CI's `images` job builds them with `docker compose build` on each
push and pull request.

**Can you run it?** The router image starts and answers `/health` with none of the four
runtime JSON files present: the image (`services/router`) does not read them. To generate it
needs an ollama it can reach (`RAMEAU_OLLAMA_URL`). `deploy/compose.yaml` bind-mounts the four
files, so they must exist as files before `docker compose up` (copy the `.example.json`
placeholders; a missing bind source becomes an empty directory). `shell-mcp` refuses to start
without a bearer token, by design. The published source (`harness/router/`) does read
`fleet_config.json`; its schema is not documented here -- see
[deploy/README.md](deploy/README.md#one-thing-is-still-not-ready).

What CI checks on each push: the whole test suite (`pytest`, the count is in each run's log),
the credential scanners (gitleaks, the private-literal scan and the maintainer's deny-list) over
the tree and the history, the three image builds, and the Compose stack parsing with three
services.
[How to deploy the stack](#how-to-deploy-the-stack) documents the real path end to end and
marks which steps are verified.

Licensed under the [Apache License 2.0](LICENSE).

## Why this exists

Most routing layers assume a cloud provider and optimize for cost per token. RAMEAU assumes
the opposite: the models are already running on hardware you own, the marginal cost of a
token is electricity, and the thing worth optimizing is **latency against answer quality**.
A request that a 4B model answers correctly should not wait on a 30B model.

That inverts several design choices:

- **Classification happens before generation**, not as a model call. A routing decision that
  costs a model call has already spent what it was trying to save.
- **A cache sits in front of the classifier**, because in practice a large share of traffic
  is near-duplicate.
- **Tiers degrade rather than fail.** When a tier is down the cascade continues to the next
  one; the caller gets a slower answer, not an error.
- **Empty content is a normal outcome, not a failure.** A reasoning model can exhaust its
  token budget before it produces visible output, and a correctly behaving tool-calling
  model returns empty content with its payload in `tool_calls`. A router that treats either
  as an error produces retry storms.

That last point is the one most likely to bite an integrator, which is why it is in the
README rather than buried in a troubleshooting page.

## Shape

```
client (OpenAI-compatible)
        |
        v
   +----------+     cache hit -> served
   |  router  |---> classify ---> tier selection ---> cascade
   +----------+
        |
        v
  local model hosts (one or more), each serving one or more tiers
```

Everything above the model hosts is in scope for this release. The model hosts themselves
are not: RAMEAU talks to an existing OpenAI-compatible server and does not manage weights,
GPUs or inference runtimes.

## What this is not

- **Not a model server.** It routes to one; it does not run one.
- **Not a cloud gateway.** There is no cloud provider in the default path.
- **Not a benchmark harness.** Throughput figures belong to the hardware, and a routing
  layer that published them would be comparing machines rather than configurations.
- **Not a drop-in replacement** for a hosted API's full surface. See RELEASE-SCOPE.md.

## What is here and working

File-level, because "working" is a claim and a file is checkable.

**`shared/resolver.py` -- the one real module (654 lines, stdlib only).** Each endpoint in
its registry is resolved here, from the environment, with no fallback to a literal address.
Three properties, all of them behaviors rather than intentions:

This paragraph claimed "and nowhere else" until 2026-11-02, and that was too strong. The
session assembling the release reports that `fleet_config.json` -- one of the four runtime
files the stack bind-mounts, re-read on mtime change -- carries a `tiers[].base_url` per
tier, each a full `scheme://host:port`. Those are addresses the router talks to, and they
reach it without passing through the environment or through this registry. So the registry
covers what it covers; it is not the only address surface. That cannot be verified from this
repository, because `fleet_config.json` is not in it yet; RELEASE-SCOPE.md records it as an
assembly obligation rather than leaving the stronger claim standing.

- **No fallback to a literal address, ever.** An unset endpoint raises `ConfigError` at the
  point of resolution, naming the variable, what breaks without it, and a well-formed
  example. There is no default URL anywhere in the registry.
- **A redacted placeholder is refused loudly.** The private archive's addresses had been
  masked in place, which left call sites defaulting to values like `http://192.168.x.4:8089`
  -- not a leak, and not a working value either. Returned to a caller, such a value fails
  several layers down as a DNS error, far from the thing the operator actually got wrong.
  The resolver refuses it with the host quoted and the word "redacted" in the message. The
  rule is shape-based (four fields, at least one real octet, each non-octet field at most
  two characters) and its blind spots are written down in the docstring rather than left to
  be discovered -- `1.2.3.foo` and `x.x.x.x` pass, and the module says why.
- **An empty value counts as unset.** Compose's `env_file` injects each key in the file, so
  a blank-valued example arrives as set-but-empty for all nine endpoints. Treating that as
  an error would hard-fail a core-only deployment on exactly the endpoints whose
  `required_for` tags exist so they can be left out.

It also carries the endpoint registry itself: nine endpoints, each with its canonical
variable, its compatibility aliases, the capability it unlocks, a host-side example, the
port the service **listens on**, and a `PROVENANCE` entry naming the artifact that number
was read out of. `listens_on` is deliberately not the same field as the port inside
`example`: the first is what a process binds, the second is a host-side value that may go
through a published port. Conflating them is what put six wrong ports in the generated
compose profile before 2026-10-27. Of the nine endpoints, three (`router`, `router_chat`,
`router_health`) are anchored to an artifact that ships in this repository and can therefore
be checked here; the other six cite an artifact in the private archive, and `PROVENANCE`
says plainly that this is weaker and what it cannot catch.

**`shared/test_resolver.py` -- 87 tests, all passing.** Measured on 2026-11-02 with
Python 3.11.9 and pytest 9.0.2:

```
python -m pytest shared/test_resolver.py --tb=line -q
```

They cover the resolution rules above, each shape of redaction the archive used, the
permissive side (a legitimate all-numeric DNS label such as `10.infra.example.com` must not
be called a mask), the error-message contents, and the registry's own invariants -- that no
example is a private address, that no canonical variable name carries a machine or
accelerator name, that a declared host/listen port divergence actually diverges, and that
the registry agrees with `deploy/images/router/Dockerfile` and `deploy/compose.yaml` on the
router's port.

**The two generated example env files.** `.env.example` and
`deploy/profiles/compose.env.example` are both produced by `shared/resolver.py --write-examples`.
There are deliberately two, and one file could not serve both cases: `.env.example` carries
loopback values, for running the router directly on a host, while
`deploy/profiles/compose.env.example` addresses services by **name**, for running inside a
container network -- where loopback is the container itself, so a host-oriented file points
each endpoint at nothing. CI regenerates both and diffs them against what is checked in, so
"generated from the registry" is a gate rather than a header comment.

**`.github/workflows/ci.yml` -- the CI gate.** Six jobs. The secret scan runs gitleaks over
each object in the full history -- not the working tree, which needs `--no-git` and is the
hook's separate advisory pass; on a clean CI checkout history is a superset, so nothing goes
unscanned, and this sentence said "working tree *and* full history" until 2026-11-03, which
was a claim about a check that had not run. Before trusting a clean report it plants a
generated high-entropy AWS-shaped key in a scratch repository outside the workspace and
requires gitleaks to flag it -- because a scan that cannot be shown to fire is not evidence.
The canary is generated rather than written literally for two reasons: a literal key would
itself be a finding in the workflow file, and AWS's documented example key is allowlisted by
gitleaks by default, which is how the first version of that control failed. The build job
byte-compiles, runs the tests, regenerates and diffs both env examples, asserts the
in-network profile contains no loopback, and validates both compose files by path -- with a
control that asserts the stack still **refuses** to resolve when `RAMEAU_OLLAMA_URL` is
unset. Its loopback check and its license check each run against a planted match and a planted
near-miss before they are pointed at the real file, through the same function rather than a
retyped copy of the pattern -- a control that retypes the pattern tests a different pattern. The image job builds both images **through compose**, because the thing most likely to
be wrong at step 5 is the wiring rather than either Dockerfile -- each service's context is
`../services/<name>` and its Dockerfile is outside that context -- and `docker build` would
exercise none of it. All three contexts now exist, so that job gates rather than skipping --
it did start gating the moment the directories appeared, with no edit, which is what it was
written to do. It asserts `compose.yaml` and the Dockerfiles are present *first*, so that
"skipped" cannot be what a broken checkout looks like. Each build step is written to pass on an
empty tree and to start doing real work the moment source appears, so the gate does not have to be
switched on later.

**The step-4 preflight** is the fourth job, and it exists because `RELEASE-SCOPE.md` had
accumulated a page of obligations on the moment the source lands -- each measured, each
correct, and each enforced by nothing but a reader remembering them. It asserts them in one
place: that both ignore files sit where Docker actually reads one, that no GPL `.jar` or model
weight is tracked, that `NOTICE` appears the moment any font does, and that each tracked file
carrying a shebang is `100755` *in the index* -- git's record is what travels, and this tree is
assembled on Windows, which has no executable bit. Seven further obligations need the
assembled source and are reported **deferred by name** rather than counted as satisfied, among
them the one that is silent in both directions: a router module outside `backends/` or
`shared/` is dropped twice, by the ignore file and by no `COPY` naming it, and fails at import
after a green build. The job reports one of four states by name, and says in its own output
which obligations it *cannot* check so that they fall to step 5 rather than passing quietly.

**No count in this repository is written beside the set it describes.** A sweep of the CI
gates reported "twelve matchers" when there were 21, and its own correction reported 21 when
there were 22 -- the list had been built by reading the jobs rather than by asking them, and
it had drifted twice. The `census` job now derives the population from the source: it
discovers the workflow files, the jobs, the files to scan, the declared matchers, the arms and
the step-4 obligations, asserts the correspondence **by name** -- an **unarmed check** and a
**stale arm** are different bugs and are reported separately -- and prints only numbers that
are the length of a list it built. A pattern added anywhere in a `run:` block without a
declaration fails that job with its file and line, which is what keeps the registry from being
a list in disguise, and each `Dockerfile.dockerignore` in the tree is discovered as a matcher
whose name comes from its path, so a third service's pattern set cannot arrive without an arm.
The floors it carries are floors and not pins: they catch a matcher deleted *together with*
its arm, which set equality cannot see, and they do not go red on growth.

**`tools/ci/arms.sh` -- the failing arm for each gate, committed and run.** One command,
70 arms, under a minute, and the `arms` job runs it on each push: the census proves each
matcher *has* an arm, and only running them proves the arm still fires. Each clones this
repository, mutates the clone, runs one CI step against it and requires the check to catch the
mutation. A mutation that itself fails is reported as such rather than scored as a pass --
which is how a `git add` silently refused by `.gitignore` was caught reading green. The seven
step-4 obligations that need an assembled source tree are armed against a planted stub, so the
preflight reports them as *deferred with their arms already written* rather than merely
deferred.

**Each pattern-based matcher in CI has a planted positive and a planted near-miss**, and each
reports by name. Three times a check here has printed a clean verdict because its matcher could
not match its subject -- most recently the preflight's own flat-module `find`, where `*`
crossing a `/` in a `-path` glob made the most valuable assertion in the job inert on the day
it merged. An empty result is not an absence, and a matcher that flags *everything* prints
`control ok` exactly as loudly as one that flags nothing, so each of the **thirty-four** is
exercised both ways: the regexes, the `find` and `git ls-files` patterns, the `jq` selectors,
`grep`'s three-way exit, and the violation counter against sets of known size. The plants run on each
push whether or not a source tree exists, against trees built and discarded in the step.
Among them the `images` job builds a **planted build context** against each
`Dockerfile.dockerignore` and compares the transferred file list exactly -- which is how the
credential block in both files was found to be matched against a single path segment, so that
`backends/.env` and `public/leak.key` reached the context while the block written to exclude credentials
said nothing about either. Both now carry `**/`. See `RELEASE-SCOPE.md`.

**`tools/git-hooks/pre-push` -- the fail-closed local secret gate.** GitHub secret scanning
and push protection are enabled on this repository (since 2026-12-01, when it went public).
Push protection only knows provider token formats, and CI only runs after a push has landed,
by which point rotation rather than deletion is the remedy -- so the hook keeps a
block-before-it-leaves gate locally, with gitleaks' wider rule set. It runs the same generated-canary control, scans
local history as the gate, and scans the working tree as an **advisory** pass -- advisory
because `--no-git` also reads untracked and gitignored files, so a local `.env` would
otherwise refuse each push, and a gate people turn off protects nothing. Install it with
`git config core.hooksPath tools/git-hooks`. With gitleaks absent it refuses the push rather
than waving it through.

**The rest of the scaffolding.** Apache-2.0 `LICENSE`; `SECURITY.md`, which routes reports
through GitHub private vulnerability reporting and states a realistic one-week
acknowledgment rather than an aspirational one; a `.gitignore` written as the second of
three credential layers; `.gitattributes` normalizing the tree to LF because it is assembled
on Windows and runs on Linux; `RELEASE-SCOPE.md` as the scope contract; and
`deploy/`, which is documentation and configuration that is correct for the point at which
the source lands -- see the deployment section below for what that means today.

## What needs development

**The assembly order is complete.** RELEASE-SCOPE.md records its six steps and the scope rulings
(the portal and autopilot ruled in on 2026-10-27; the shell-MCP server and delegated tool execution --
the decomposer, `bifrost_delegate` and `igor_tool_loop` -- ruled in on 2026-11-03). Read them there.

### A required `NOTICE` file

Nine bundled `.woff2` faces (Instrument Sans, Instrument Serif, JetBrains Mono) and their
three license texts are in the release set under **SIL OFL 1.1**. That is compatible with
Apache-2.0 but is **not** Apache-2.0, so the third-party attribution has to be stated rather
than implied by the root `LICENSE`. [`NOTICE`](NOTICE) carries it; it landed with the fonts
in `245d1a9`, naming each face by family, and declaring that the faces are subset.

### Also outstanding

- **The router's dependency manifest is floors, not pins.** `deploy/images/router/Dockerfile` installs
  `services/router/requirements.txt`, which is tracked: five `>=` ranges and one exact pin (`numpy`,
  for the routing cache). Two builds of one commit at different times can therefore resolve different
  versions; pinning them needs a reading from an environment that serves traffic.
- **The four runtime JSON files** (`fleet_config.json`, `capability_registry.json`,
  `capability_profiles.json`, `bifrost_shell_policy.json`) ship as `deploy/config/*.example.json`
  placeholders, and **their schemas are not documented.** The image does not read them; Compose
  mounts them, so they must exist as files. The published source (`harness/router/`) reads
  `fleet_config.json` for its tier mapping and re-reads it on mtime change.
- **`docs/` holds one record so far** (`docs/REMOTE-REFS-RECORD-2026-11-09.md`). The archive's `docs/` tree
  is excluded as internal, so other documentation there is new writing.

## How to deploy the stack

This section documents the real intended path, taken from `deploy/compose.yaml`,
`deploy/compose.no-egress.yaml` and the two Dockerfiles as they stand. Read it with
[`deploy/README.md`](deploy/README.md), which is the longer operator walkthrough.
**[What works today](#what-works-today-and-what-is-blocked) is the last subsection, and a
reader in a hurry should read it first.**

### What the stack defines

Three services on one bridge network named `rameau`.

| service | what it is | container port | published by default |
|---|---|---|---|
| `router` | the OpenAI-compatible endpoint, the pre-generation classifier, tier selection and the cascade, plus the routing cache -- **off unless switched on**, see below | 8080 | `127.0.0.1:18080` |
| `portal` | the existing web UI, as it stands -- nginx serving a Vite bundle | 80 | `127.0.0.1:13110` |
| `shell-mcp` | the delegated-shell MCP server, static-analysis subset only: `run_ruff`, `run_mypy`, `run_checks`. Bearer-authenticated, and it **refuses to start** without a token of at least 32 characters | 8086 | `127.0.0.1:8086` |

Override the published addresses with `RAMEAU_ROUTER_PUBLISH`, `RAMEAU_PORTAL_PUBLISH` and
`RAMEAU_SHELL_MCP_PUBLISH`.
Both defaults bind **127.0.0.1 explicitly**: a bare `18080:8080` would bind `0.0.0.0` and
publish a router that proxies to a local model to each machine on the host's network. If
you want a port exposed, override the variable, so that the exposure is something somebody
wrote down.

Inside the network the router is `http://router:8080`. That is the port the container
listens on and it is **not** the port the private deployment published -- an in-container URL
built from a host-side port resolves to nothing.

### The routing cache ships, and ships OFF

The router image contains the routing cache: `routing_cache.py` and
`routing_cache_serve_path.py`, byte-identical to the published source under `harness/router/`
with a test pinning them that way. It answers a request from a previous classification when a
prompt's embedding is a near neighbour, skipping the classifier.

**It is inert until an operator sets `BIFROST_ROUTING_CACHE_SERVE`.** With the variable unset,
`serve_enabled()` is false, no cache object is constructed, no persisted file is read, and the
classifier runs exactly as it would without any of this. That is the shipped default and it is
not a soft default: the switch is read before any other work the feature would do.

Turning it on needs an embedding endpoint, `RAMEAU_EMBED_URL`. There is **no literal
fallback** -- the published source defaults this to a private LAN address, and this release
resolves it through `shared/resolver.py`, which raises instead. An unconfigured embedder
therefore degrades to plain classification and logs why, rather than reaching for somebody
else's network.

| variable | effect | default |
|---|---|---|
| `BIFROST_ROUTING_CACHE_SERVE` | the switch; nothing is built without it | unset — off |
| `RAMEAU_EMBED_URL` | where embeddings come from; required once serving | unset — raises |
| `BIFROST_ROUTING_CACHE_SERVE_BANDS` | which bands it may answer | all four |
| `BIFROST_ROUTING_CACHE_THRESHOLD` | cosine similarity floor for a hit | 0.85 |
| `BIFROST_ROUTING_CACHE_CONF_FLOOR` | confidence a stored entry needs to be usable | 0.7 |

`/status` reports the live state under `routing_cache`, separately from whether the switch is
set, because those come apart: the switch is read at startup, so exporting it into a running
container changes the reported flag and nothing else.

**The autopilot is not included.** It was considered alongside the cache and deliberately left
out; `RELEASE-SCOPE.md` records that as a ruling rather than an oversight.

**There is no `ollama` service, and that is not an omission.** A container that wanted the
accelerator would need device passthrough, which ties the stack to one vendor's driver stack
on one kind of host. Inference stays on the host and the router gets a URL. `arbiter`, `kb`,
`broadcaster` and `search` are absent for a different reason: none of their images is part of
v0.1, so defining them here would describe a stack this repository cannot build. They are
URLs if you have them and blank if you do not.

The `portal` service declares `depends_on: router`, which is **start ordering only** --
Compose's plain `depends_on` waits for the container to start, not for the application to be
ready. The portal tolerates a router that is not up: those routes 502 until it is.

Both services get `extra_hosts: host.docker.internal:host-gateway`. Without it, that name
does not resolve inside a container on a Linux host, and the symptom is misleading in both
services -- but not in the same way, and the portal's is worse than this README said until
2026-11-02.

- **The router starts and each generation request fails.** The address is resolved per
  request, so the process comes up and the failure arrives later, looking like a model fault.
- **The portal does not start at all.** nginx resolves a *literal* upstream name at
  config-load time, so an unresolvable one is fatal: `[emerg] host not found in upstream`,
  and the container exits and crash-loops rather than serving anything. This README
  previously said the SPA kept serving while the panels sat empty. That is request-time
  behavior, and it is wrong for a literal upstream -- measured by running the pinned
  `nginx:alpine` against a literal name that does not resolve.

The portal's `nginx.conf` is **not in this repository** -- it arrives with the unassembled
`services/portal/` build context. What the correction rests on is therefore worth stating
precisely, because the two parts are not equally strong. The nginx behavior was
**reproduced here**, by running the pinned `nginx:alpine` against a literal upstream name
that does not resolve and watching the container exit; that is a measurement, not a report.
What the assembling session supplied is only *which* routes are literal: of eight live
`proxy_pass` directives, five are literal `host.docker.internal` upstreams resolved at
config load, and three are variable upstreams behind a single `resolver` directive, resolved
per request. No other literal host exists in the file. Three further directives are
commented out, which is why a bare `grep -c proxy_pass` returns eleven.

The verdict does not actually depend on that split: one unresolvable literal is enough to
fail config load. And the file's variant is settled -- the release derives from the live
one. See RELEASE-SCOPE.md.

### Keeping private requests local (v1.1)

#### What is guaranteed, and what is detection

Read this first; the rest of the section depends on it.

1. **The guarantee is the `local` directive and the offline modes, not detection.** For data that must
   never leave your machine, send the request with **`X-Bifrost-Egress: local`**, or run the router in an
   **offline mode**: `WORKSHOP_OFFLINE` (image and published source) or `JARVIS_OFFLINE` (published
   source). What each one guarantees, on the paths listed under "Where the hold is tested":
   - **`X-Bifrost-Egress: local`** (any value other than exactly `cloud`): the request has no cloud tier in
     its cascade, its TWO_PASS review is not run, its AUTOPILOT legs (including `/ap` and `/autopilot` typed
     in chat) refuse every cloud leg, it runs no web search through the enrichment search or the tool loop (the explicit `GET`/`POST /search` and `POST /fetch` endpoints do not read the directive online -- do not call them with private text), and no LangSmith / LangChain trace is uploaded
     while its graph run is held -- whatever it contains.
   - **An offline mode, or air-gap** (`BIFROST_AIR_GAPPED=true`, published source): **no cloud tier and no
     outbound web request, on every path.** No cascade lists a cloud tier; the image's TWO_PASS never runs
     its cloud review; and the published source makes no web search or page fetch -- the enrichment
     search, `content_fetch`, `GET`/`POST /search`, `POST /fetch` (403 `OFFLINE_NO_OUTBOUND`) and the tool
     loop's `web_search` tool are all refused, and so are the GitHub webhook's PR fetch and comment and
     the Langfuse trace export, and so is the tool loop's Home Assistant breach webhook and the LangSmith / LangChain trace upload (see
     "Outbound clients" below). Tests assert each of these, in both trees
     (`test_offline_modes_have_no_cloud_tier`, `test_image_offline_mode_has_no_cloud_tier`,
     `test_offline_two_pass_never_reaches_a_cloud_reviewer`, `test_offline_*_no_outbound`).
     A transport-level guard backs this in both trees (`transport_guard.py`): while an offline mode or
     air-gap is active, a TCP connection or name lookup made through Python's `socket` module or asyncio's own
     event loops, to a host other than loopback and the configured local model and service hosts, is refused
     with `OFFLINE_NO_OUTBOUND` and logged, whichever client makes it -- `httpx`, `requests`, `urllib`,
     `aiohttp`, asyncio streams or `socket.connect` (`test_rc12_transport_guard.py`,
     `test_image_offline_refuses_every_planted_client_and_online_does_not`). The configured search engine is
     refused by host and port even on loopback, and the router refuses to start on an event loop the guard
     does not patch (uvloop). What the guard does not see is listed under "Outbound clients" below.
   - **The durable switch is the environment, not the API.** `POST /mode` (which needs the
     `X-Bifrost-Control` token, below) changes the mode **in memory only**: a restart returns to the
     configured mode. **Set `BIFROST_AIR_GAPPED=true` in the environment** (published source) for an
     air-gap that survives a restart -- this is the recommended way to run offline. In the published
     source the Arbiter follower **never moves the router out of an offline mode**, whoever set it -- the
     configured mode, an earlier Arbiter confirm or `POST /mode`. Only
     an authenticated router `POST /mode` lifts it.
   - **Control endpoints need a token.** `POST /mode`, `POST /strategy` and the chat command
     `/review on|off` change routing for every later request, so they require the header
     `X-Bifrost-Control` matching `BIFROST_CONTROL_TOKEN`: with no token configured they answer **503**
     (closed), with a wrong or missing header **401** -- in both trees . With the
     token, `/review on|off` works in both trees (the published source refused it even with the
     token). The image's `/bifrost light|dual|heavy` (a profile label `/status` shows) needs the same token; in
     the published source it changes nothing. The Arbiter's mutating endpoints -- `POST /mode`, `POST`/`PATCH /board/tasks`, and the
     `/n8n/...` writes -- need the same header and the same `BIFROST_CONTROL_TOKEN` in the Arbiter's
     environment (its `POST /mode` was open, and the router followed it). In the published source
     `POST /fleet/load` (it loads a model and rewrites `fleet_config.json`) needs the same token when no
     `BIFROST_API_KEY_ADMIN` is configured, and the admin key when one is; the portal's model-load button
     sends neither header, so it is refused until the operator calls the endpoint with one.
   - **`POST /airgap` with `{"air_gapped": true}` is open on purpose**: it can only turn cloud OFF, the safe
     direction, and it latches until a restart. That also means any caller that can reach the router can stop
     its cloud tiers until a restart -- keep the router off untrusted networks. Clearing it needs the token,
     and is refused (409) while it is latched.
2. **The privacy filter is best-effort pattern matching.** It recognises the shapes in the table below and
   misses the ones listed under "Known misses" -- and, like any pattern matcher, formats nobody has listed
   yet. It keeps a request local when it recognises private material; it cannot promise to recognise all
   of it.
3. **The leak check is a second detection layer, not a guarantee.** It refuses a cloud send that still
   carries a credential the same patterns recognise. A credential neither layer recognises is sent.

If you find a credential format the filter misses, see SECURITY.md ("Reporting a missed credential
format").

#### Outbound clients, and what an offline mode does with each

An audit of the outbound clients in both trees (`httpx`, `requests`, `urllib`, `aiohttp`, sockets, Langfuse,
webhooks), and of the installed SDKs that can send telemetry on its own (tracing, error reporting,
analytics). There is no SMTP or Telegram client; the one notifier is the tool loop's Home Assistant breach webhook
(below). The image (`services/router`) installs no tracing, telemetry or error-reporting SDK at all:

| client | where it goes | offline mode / air-gap |
|---|---|---|
| cloud tiers (`backends/anthropic.py`, `backends/openai_compat.py`) | a hosted provider | no cascade lists one (both trees) |
| web search (enrichment, `/search`, tool-loop `web_search`), `content_fetch`, `/fetch` | the configured SearXNG, third-party pages | refused (`offline_guard`) |
| `POST /webhook/github` -> `pr_review` diff fetch and comment | `api.github.com` | refused, 403 `OFFLINE_NO_OUTBOUND`, and the two helpers refuse too |
| Langfuse trace export (`langfuse_client.py`) | `LANGFUSE_HOST`, only when the three `LANGFUSE_*` variables are set | not sent |
| tool-loop breach alert (`igor_tool_loop._ha_notify_breach`) | `HA_WEBHOOK_URL`, only when it is set | not sent: the breach is logged locally only |
| LangSmith / LangChain tracing (`langsmith`, pulled in by `langgraph`; each `router_graph`, `subtask_graph` and `autopilot_graph` run) | `api.smith.langchain.com` (or `LANGSMITH_ENDPOINT`), only when `LANGSMITH_TRACING` / `LANGCHAIN_TRACING_V2` and an API key are in the environment -- the router does not set them, but a LangChain developer's shell often does. Each run's state, prompts included, is uploaded when tracing is on | not sent: `offline_guard.install_tracing_guard()` answers "tracing off" to langsmith and langchain-core, sets those variables to `false` and makes the LangSmith client drop anything it tries to send -- while the router is offline, **and also online while any held graph run is in flight** (`X-Bifrost-Egress: local`, or private material in the request); the operator's values come back once neither holds. Online with nothing held, a run is traced as the environment says: unset the variables if you do not want that |
| `prometheus-client` (`/metrics`) | nowhere: an exporter that is scraped; it pushes nothing | nothing to stop |
| the KB service (`harness/kb`, its own container -- not the router) | ChromaDB's anonymous telemetry (PostHog) is off in code (`anonymized_telemetry=False`, and `capture` is a no-op); OpenTelemetry is installed as a ChromaDB dependency and exports nothing unless an OTel endpoint is configured; the reranker (`sentence-transformers`) downloads its model from the Hugging Face Hub the first time it loads | the router's offline mode does not reach this container. For an offline deployment, pre-load the reranker model and set `HF_HUB_OFFLINE=1` and `HF_HUB_DISABLE_TELEMETRY=1` in its environment |
| `langfuse_trace_reader.py` | `LANGFUSE_HOST` | an operator tool run by hand; it reads traces and sends no request text |
| ollama backends, the Arbiter, the KB, embeddings, the NPU classifier, n8n, warm-up, `bifrost_delegate`, `bifrost_shell`; also the Anthropic shim's call back into the router (`anthropic_adapter.py`), the Anthropic-native passthrough to an ollama host (`anthropic_passthrough.py`), the decomposer's model eviction (`autopilot_graph.py`), the subtask embeddings, AIO sandbox and KB calls (`subtask_graph.py`), RAG embeddings (`rag_inject_chromadb.py`, `embed_similarity.py`), the KB ingest pipeline (`harness/kb/pipeline.py`) and the image's routing-cache embeddings (`routing_cache_wiring.py`) | hosts you configure for your own fleet | not an egress path: these are your machines. Point them at a public host and it is one -- the offline mode does not police addresses |
| `harness/router/.github/scripts/ai_review.py` | GitHub / a model API | a CI script; it is not part of the router |
| a client not listed here (a new dependency, a plain socket) | any host | refused by the transport guard (both trees): offline, only loopback, the configured ollama / tier hosts and the router's own local services (KB, embed, Arbiter, broadcaster, MCP gateway) are reachable; `BIFROST_OFFLINE_ALLOW_HOSTS` adds hosts. The configured search engine is refused by host and port, also when it listens on loopback |
| what the transport guard does not see | any host | unconnected UDP (`sendto` / `sendmsg`; a TCP send that names a destination, such as Linux `MSG_FASTOPEN`, is refused like a connect), a socket method captured before the guard installs or `_socket` used directly, `gethostbyname*` / `gethostbyaddr` / `getnameinfo`, and child processes. Offline, a `*.localhost` name is answered as loopback by the guard itself, without the resolver (rc14). The deny list (rc13) judges the port NUMBER (a service name such as `http` is read from the local services database) and the addresses a deny-listed host has resolved to through the guard, not only the strings it was given (rc16). Consequences and limits: an ALLOWED endpoint that shares an address and port with a denied name is refused too; an address allowed as an IP literal, whose deny-listed name nothing ever resolved through the guard, is not linked to it; a name falls out of the table of resolved names after 1024 newer ones, and a name that is not a deny-listed host keeps its 64 most recently resolved addresses (a deny-listed host is neither capped nor evicted; the addresses of separate lookups are united, so a v4 lookup followed by a v6 lookup keeps both); resolution that bypasses the patched `getaddrinfo` is not seen (above); and two unrelated names behind one address are treated as one endpoint on the denied port. A review of both trees (2026-12-02) found one router path among these, and it is opt-in: `BIFROST_LOCAL_PYTEST=1` runs model-written code under `pytest` in a subprocess the guard does not cover. Leave it unset offline |

The GitHub webhook also **requires `GITHUB_WEBHOOK_SECRET`**: unset, it answers 503 and calls nothing (it used
to skip the signature check, so any caller could make the router call GitHub).

The router can send a request to a cloud tier, either because the cascade for its band lists
one or because each local tier before it failed. From v1.1 the router first checks whether
the request may leave the machine. If the messages carry private material (the table below),
the cloud tiers are dropped and the request is served locally. If no local tier is left, the
answer is **503** with `error.code` **`EGRESS_HOLD_NO_LOCAL_TIER`** -- the same status and code on
`/v1/chat/completions` (image and published source) and on the published source's `/v1/messages`
(in the Anthropic error envelope). The request is not sent to the cloud.

A caller can force the same hold with the header `X-Bifrost-Egress: local`. **Any value other than
exactly `cloud`** (case and surrounding spaces ignored) is read as `local` -- `Local`,
`local, cloud`, `local-only` or a typo all hold, so a directive the router cannot read fails closed.
So does a header that is present but **empty**, or has an empty item (`X-Bifrost-Egress:` with no
value, `,`, `cloud,`). The router reads **each** `X-Bifrost-Egress` field of a request: sent twice,
the header is `cloud` only if both fields say `cloud`, in either order (a second, empty field holds).

**The leak check (on by default).** Independently of the filter, the router refuses to send a
cloud tier a payload that still carries a credential (the credential rows of the table below:
`SECRET`, `KEYVALUE`, `AUTHHEADER`, `BEARER`, `PEM`, `DBURL`, `JWT`, `HEXSECRET`). In the
published source that is what is left **after** the mask, so in practice a credential the
mask could not reach (a credential used as a JSON key, for example); in the image, which has no
mask, it is any credential the patterns recognise -- so an exempt source or `BIFROST_PRIVACY_FILTER=off`
lets private context (paths, addresses, terms) out, and a recognised credential is refused; one the
patterns do not recognise (see Known misses) is sent. A refused request is held like any
other: served locally, or **503 `EGRESS_HOLD_NO_LOCAL_TIER`** with `hold: leak`. The check runs
before routing and again at the dispatch point. `BIFROST_EGRESS_LEAK_ENFORCE=0` turns refusal
back into a log line -- except for a payload nested more than 32 levels deep, which the mask and the
check cannot read: that is refused as `SCAN_ERROR` with the leak check on or off (a value that cannot be read
cannot be masked).

#### Where the hold is tested

The guarantee is what the tests check, and nothing more. In the **image** (`services/router`):
the classifier's cascade and TWO_PASS (a held request does not take it), on `/v1/chat/completions`.
In the **published source** (`harness/router/`), one matrix test
(`harness/router/tests/test_rc3_egress_matrix.py`) drives each combination of

| dimension | values |
|---|---|
| strategy | INTERACTIVE, TWO_PASS, PIPELINE, FANOUT, AUTOPILOT |
| how the request is addressed | the classifier's cascade; `X-Tier-Override` to a local tier; `X-Tier-Override` to a cloud tier; a model alias for a local tier; a model alias for a cloud tier; `/v1/messages`; the A2A endpoint `/a2a/v1/` (`message/send`) |
| tools | with and without tool definitions (the tool-aware reroute) |
| held by | private material in the prompt; `X-Bifrost-Egress: local` on a clean prompt |

and asserts that no cloud tier is ever dispatched, drafted on, used as a reviewer, a pipeline
stage, a fan-out candidate or an AUTOPILOT leg. Each mode that can legitimately reach cloud has a
control cell that must reach it when nothing is held. Other tests cover: `/autopilot/submit`;
AUTOPILOT legs on paid and free cloud tiers, including the leg tool loop
(`BIFROST_LEG_TOOL_LOOP=1`); knowledge-base enrichment that adds private text after the prompt
was checked (the request is decided again on the enriched text); web search, which a held request
does not run -- neither the enrichment search (`X-Web-Search: true`) nor the `web_search` tool of
the server-side tool loop (`X-Tool-Loop`, and AUTOPILOT legs that use it); the leak check, at the
decision and at the dispatch point, on chat, `/v1/messages`, the TWO_PASS review and AUTOPILOT
legs; repeated `X-Bifrost-Egress` fields; and the final check before dispatch, which removes any
cloud tier that reached a held cascade and logs it as a routing bug.

**Not covered by a test, so best effort:** streaming responses (`"stream": true` -- they take the
same routing code, but no test drives them through the matrix), `/v1/completions` (served by a
fixed local tier), slash commands other than `/ap` and `/autopilot` (tested), and any endpoint or strategy not named above. If you rely on
the hold for one of these, test it in your deployment.

**Internal re-dispatch.** Two components send a caller's request on to the router again: the A2A
handler (over the router's own loopback) and `anthropic_adapter.py`. Both carry
`X-Bifrost-Egress` and `X-Bifrost-Source`, and the A2A handler also decides the hold itself and
sends `local`. `bifrost_shell.py` and `bifrost_delegate.py` are clients that start their own
requests; they set their own headers.

#### What the filter catches

Each row has a test in `harness/router/tests/test_rc11_review10_fixes.py`, `test_rc10_review9_fixes.py`,
`test_rc9_review8_fixes.py`,
`test_rc8_review7_fixes.py`, `test_rc7_review6_fixes.py`,
`test_rc6_review5_fixes.py`,
`test_rc5_review4_fixes.py`,
`test_rc4_review3_fixes.py`, `test_rc3_review2_fixes.py` or `test_privacy_filter_rc2.py`. The credential
rows are also held to a **false-positive budget**: a corpus of 114 ordinary developer snippets
(JavaScript, Python, Go, Rust, shell, GitHub Actions and Kubernetes YAML, Dockerfiles, SQL, logs, hashes,
git output) must produce no hold and no mask change (`FALSE_POSITIVE_CORPUS` in
`test_rc6_review5_fixes.py`), and so must a second corpus of 85 snippets written by an independent
reviewer (`REVIEWER_FALSE_POSITIVES` in `tests/rc7_corpora.py`); that reviewer's 26 realistic
credential leaks must all hold and be fully masked (`REVIEWER_TRUE_POSITIVES`). A third
reviewer's corpora are fixtures too (`tests/rc8_corpora.py`): 71 ordinary snippets and 15 type annotations
must not hold, and 39 of its 40 credential leaks must hold and not be sent in the clear in each of four
contexts -- plain content, tool-call arguments as a JSON string and as an object, and a `tool_result` (the
fortieth, a `Cookie:` header, is a pinned known miss). So are a fourth reviewer's
(`tests/rc9_corpora.py`: 79 ordinary snippets; 67 leaks in six contexts) and a fifth's
(`tests/rc10_corpora.py`): 74 ordinary snippets, as content and as tool-call arguments, must not hold or change;
of 42 leaks, each in nine contexts -- plain, a code fence, tool-call arguments as a string and as an object, a
tool result, a JSONL log line, an Anthropic `tool_result`, double-escaped JSON and CRLF -- 41 must hold, fail
the image's leak check and not reach a cloud payload in clear, not even ten characters of them; the
forty-second, a `Cookie:` header, is a pinned known miss. A sixth reviewer's
(`tests/rc11_corpora.py`): 82 ordinary snippets, as content and as tool-call arguments, must not hold or change;
of 82 leaks, each in thirteen contexts -- the nine above, a JSON object as a string, an OpenAI `tool` message, a
log line with a JSON payload, and a file cut off right after the value, with LF and with CRLF -- each leak in a
claimed format must hold, fail the image's leak check and not reach a cloud payload in clear, in each context;
the others are pinned known misses or documented exclusions. The image's own tests are
`services/router/tests/test_rc*_image_fixes.py` (`test_rc11_image_fixes.py`).

**The detection tests are generated, not collected** (`test_rc12_generated_matrix.py`). Each worked example in
the table below is a registered claim (`tests/rc12_claims.py`, 132 of them; a test fails when the table has an
example with no claim, or a claim names an example the table dropped). Each claim runs in 19 contexts -- plain,
a code fence, LF, CRLF, a bare CR, escaped CRLF, a JSON string, a JSON object, tool-call arguments as a string
and as an object, a `tool_result`, an Anthropic `tool_use` input, a `role: tool` message, a JSONL line, a
prefixed log line, single- and double-escaped JSON, a value cut off mid-way, and a value cut off before a
`[... truncated ...]` line. In each cell the request must hold on the default path and fail the image's leak
check, and under each documented override (`X-Bifrost-Egress: cloud` with a tier override, an exempt source,
the filter off), with the leak check on and off, no ten characters of the value may reach the cloud payload. A
coverage test fails when a context, claim or override is defined and not used. One cell is a pinned known miss
(below). A value fuzz draws passwords from the full printable set -- quotes, backslashes, `; , ) ] } @ : / + =`
and backticks -- in five syntaxes (dotenv, JSON, Python, SQL, YAML); a drawn value the table excludes (no letter
and digit, a template, a value starting like syntax, an identifier or member access unquoted) is redrawn and
counted. Reviewers 1-5's own probe scripts run as frozen fixtures (`tests/reviewer_probes/`,
`test_rc12_reviewer_probes_1_5.py`), and the claims in this section, the release notes and SECURITY.md are
checked by `tools/check_claims.py` in CI.

**Text inside another string.** A tool call's `arguments` is a JSON *string*; text pasted into it,
or into a log line or a JSON value, carries its line breaks as the two characters `\n` (and `\t`,
`\r`). The filter reads such text both ways: a string that holds a JSON object or array is decoded and
its contents scanned (and, in the published source, masked through the decoded structure and re-encoded),
and a literal `\n`, `\t` or `\r` counts as a line break for `KEYVALUE`, Dockerfile `ENV`, PHP `define`
and `AUTHHEADER` -- so `...\nSECRET_KEY = '...'` holds like the unescaped line. A line may end in
LF, CRLF or a bare CR, or in an escape of any of them (`\n`, `\r`, `\r\n`), for each row that reads a line
end: an unquoted `key: value` in a Windows-saved compose file, Kubernetes Secret, nested YAML or INI file, an
HTTP header such as `X-Api-Key:`, and a tab-indented pair all hold.

| kind | catches | does not hold (documentation stand-ins, code) |
|---|---|---|
| `SECRET` | provider keys: `sk-ant-`, `sk-proj-`, `sk-svcacct-`, `sk-admin-`, `sk-None-`, legacy `sk-`, `github_pat_`, `ghp_`/`gho_`/`ghu_`/`ghs_`/`ghr_`, `glpat-`, `AIza...`, `hf_...`, `sk_live_`/`sk_test_`/`rk_live_`, `xoxb-`/`xoxp-`/..., `AKIA`/`ASIA` key ids, `sk-or-v1-`, `npm_`, Google `ya29.` access tokens; a Slack incoming-webhook URL (`hooks.slack.com/services/...`); SendGrid `SG.` keys; Twilio API key SIDs (`SK` + 32 hex) | a provider prefix over a run of `x`, `X`, `*` or `0` (`sk-xxxxxxxx...`, `ghp_XXXX...`); a provider's own documentation key (AWS's example key id and secret, which end in `EXAMPLE` / `EXAMPLEKEY`; anything containing `EXAMPLE`) |
| `KEYVALUE` | an assignment (`=`, `:` or `=>`) to a key that ENDS in a credential word, with a literal value of two characters or more: `password`, `DB_PASSWORD`, `DB_PASS`, `MYSQL_PWD`, `POSTGRES_PASSWORD:`, `passphrase`, `client_secret`, `GITHUB_TOKEN`, `OPENAI_API_KEY`, `AWS_SECRET_ACCESS_KEY`, `"api-key": "..."`; camelCase keys (`clientSecret`, `accessToken`, `dbPassword`, `apiToken`, `openaiApiKey`); glued keys (`PGPASSWORD`, `apikey`); PHP/Ruby `'password' => '...'`; a long command-line flag with its value (`--password X`, `--token=X`, `--api-key "X"`); a JSON pair escaped inside another string (`{\"password\": \"...\"}`). Short values count: `password=admin`, `MYSQL_ROOT_PASSWORD=pw`, `password=1234`. Also: a pair inside a nested YAML map (docker-compose `environment:`, a Kubernetes Secret's `stringData:`/`data:`, list-form `- POSTGRES_PASSWORD=...`); a JSON object pair anywhere in a request -- tool-call arguments as an object, an Anthropic `tool_use` input or `tool_result`, a tool schema's `default`/`example`/`examples`/`const` under a credential-named property; Go `:=`; prefixed string literals (`b'...'`, `r"..."`, `f"..."` without a substitution, `@"..."`) and a method called on a literal (`"...".encode()`); a URL query parameter (`?api_key=...`, `&token=...`); a key starting with `_` (`.npmrc` `_authToken=`); a quoted `curl -H 'X-API-Key: ...'`; Dockerfile `ENV KEY value`; `curl -u user:pass`; a `.netrc` `password` after a `machine` line; Docker `config.json` `"auth"` (a base64 blob); XML `<password>...</password>`; PHP `define('DB_PASSWORD', '...')`; SQL `IDENTIFIED BY '...'` / `WITH PASSWORD '...'`; an AWS secret behind its console label (`Secret access key: ...`); the role forms `CREATE`/`ALTER ROLE`/`USER ... [WITH] [LOGIN] [ENCRYPTED] PASSWORD '...'` (also inside `psql -c "..."`) and MySQL `SET PASSWORD [FOR ...] = '...'`; each row above with CRLF, CR or escaped line ends; an
unquoted value with punctuation inside it (`DB_PASSWORD=Xy7;Qz9...`, also `, ) ] } ' "` and a backtick), held and
masked whole -- trailing punctuation still ends a value (`password: hunter2},`); Azure `AccountKey=` /
`SharedAccessKey=`; an XML value on its own line between the tags; a NUMBER in an object pair (`{"password": 84729163}`, at the same length floor as text); a quoted value with an escaped quote inside it (`DB_PASSWORD="Zq\"Lk8..."`), a value cut off before its closing quote or tag -- a truncated file read (`SECRET_KEY = 'Qyk4...`, `<password>...`, `define('DB_PASSWORD', '...`, `PASSWORD '...`), six characters or more -- a prefixed literal written inside escaped JSON (`@\"...\"`, `r\"...\"`), and JSON encoded twice | a value containing `EXAMPLE` (AWS's documented example keys -- the same exclusion as the `SECRET` row, applied to assignments too: `password = "...EXAMPLE..."` does not hold); a variable as the value in an argument list or after a quoted key in a dict literal (`f(token=tok)`, `def f(token=None)`, `{'password': pw}`) and a generic call or type (`writable<string | null>(null)`); `max_tokens=4096`, `max_token=4096`, `token_type: bearer`, `password_policy: ...`, `secret_name: ...`, `bypass=1`, prose (`password: my dog` -- with `:` and no quotes the value must be the whole rest of the line), form and schema words (`Password: required`, `secrets: inherit`), a short number for a non-password word (`token=42`), masked (`********`), placeholders (`password=password`, `changeme`, `your_password_here`), templates (`${X}`, `${ X }`, `${{ secrets.X }}`, `{{x}}`, `<your-token>`), references and code (`os.environ[...]`, `cfg.secret`, `useToken()`, `env::var(...)`, `API_KEY`, `password == x`, a member access such as `response.token` or `import.meta.env.X`, `await getToken()`, `new Token()`, a shell substitution `$(...)` or backticks (also inside double quotes), a placeholder behind a provider prefix (`sk-xxxxxxxx`), a concatenation `'Bearer ' + t`), SQL placeholders (`$1`, `:token`, `@token`), `${VAR:0:4}`, `pwd: /var/www`; short flags (`-p`); stand-ins (`REPLACE_ME`, `CHANGEME`, `YOUR_API_KEY_HERE`, `insert-your-key-here`); an f-string with a substitution (`f"Bearer {t}"`); `auth:` set to anything but a base64 blob (`auth: true`, `auth: basic`); a type annotation after `:` -- a primitive type word or a CamelCase type name (`password: SecretStr`, `private_key: bytes`, `apiKey: ApiKey;`, `access_token: AccessToken`, `token: jwt`); a constant named after itself (`SET_TOKEN = 'SET_TOKEN'`, `'auth/SET_TOKEN'`), `PASSWORD NULL`, `password_encryption = '...'` |
| `AUTHHEADER`, `BEARER` | `Authorization: Basic|Bearer|Token ...`, a bare `Bearer <token>`; the header written as code or JSON: `{"Authorization": "Basic ..."}`, `{'Authorization': 'Token ...'}`, `headers["Authorization"] = "..."`, `req.Header.Set("Authorization", "...")`, a JS object, a JSON pair whose key is `authorization` or `proxy-authorization`, and `Proxy-Authorization:`; the whole token, base64 `+`, `/` and `=` included, and a JSON-escaped `\/`; a percent-encoded
byte (`%2F`) and an inner `:` | code that builds the header (`f'Token {t}'`, `'Bearer ' + t`, `"Bearer "+tok`), a template (`Bearer ${TOKEN}`), a placeholder (`Basic <base64>`), prose (`bearer token/credential`) |
| `PEM` | private key blocks: RSA, EC, OPENSSH, PKCS#8, encrypted, PGP; a base64-encoded private key block (kubeconfig `client-key-data`, a Kubernetes `tls.key`); a key with NO END line (a truncated file read, `head id_rsa`): the BEGIN line and each key-body line after it -- base64, a PEM header, blank -- joined by real or escaped (`\n`) line breaks | a base64 certificate (`certificate-authority-data`) -- it is public |
| `DBURL` | a password in the user-info part of a connection URL (postgres, mysql, redis, ...); a password
that contains `@`, masked to the last `@` before the host | a `${DB_PASSWORD}`-style template in that position |
| `JWT`, `HEXSECRET` | a JSON Web Token; a hex run of 32+ characters with a credential word in the 64 characters before it, on the same line (`api key`, `key`, `token`, `secret`, `password`, `auth`, `bearer`, `signature`, `hmac`, `private key`) | a hex run with no credential word before it: `sha256sum` output, `Digest: ...`, an image id, a git SHA, an MD5, a UUID without dashes, a request id; a digest-labelled value (`sha256:`, `md5`, `checksum=`) |
| `PRIVIP`, `CGNAT`, `PRIVIP6` | RFC 1918, link-local `169.254/16`, CGNAT `100.64/10`, IPv6 unique-local with a host part -- also inside a tag (`<host>ADDR</host>`), in angle brackets (`<ADDR>`), after a shell redirect (`>ADDR`) or an underscore (`host_ADDR`) | a four-part version pinned with `==`/`>=`/`~=`, bounded by `<` or `>` against a package name (`pkg<ADDR`, where ADDR is a four-part number), or written with a leading `v`; a bare IPv6 prefix with no host part |
| `INTERNALHOST` | hosts on private DNS suffixes: `*.internal`, `*.local`, `*.lan`, `*.corp`, `*.intranet`, `*.home.arpa` -- including in a URL, as an `ssh`/`curl` target and in prose, with any first label (`app` or `config` followed by a private suffix) | code: the suffix word used as a call or in an attribute chain (Python's thread-local helper, an object attribute), and a dotted name starting with a common code name (`self`, `app`, `config`, `ctx`, ...) when it is assigned, called, subscripted, or is the right-hand side of an assignment or a call argument |
| `WINPATH`, `NIXPATH`, `UNCPATH` | `C:\Users\<name>\...` (either slash, any case, and with doubled backslashes as pasted from JSON or a Python string), `/home/<name>`, `/Users/<name>`, `\\host\share` (also doubled) | placeholder users: `user`, `username`, `you`, `me`, `Public`, `Shared`; the default account of a CI runner or a stock cloud image (`runner`, `ubuntu`, `ec2-user`, `vagrant`, `circleci`, `travis`) |
| `EMAIL` | an e-mail address | reserved example domains (`example.com`/`.org`/`.net`, `.example`, `.test`, `.invalid`, `.localhost`), `@users.noreply.github.com`, `git@host` / `hg@host` -- an SSH remote, not a person (`git@host:org/repo.git`, and `ssh git@github.com`), the user part of a URL (`ssh://git@host/org/repo`) |
| `TERM` | any word in `BIFROST_PRIVACY_TERMS` | |
| `SCAN_ERROR` | a message the scanner cannot read, or nested deeper than it reads -- held unconditionally: also with the
leak check off, for an exempt source and with the filter off  | |

**JSON escapes**: text that carries JSON string escapes but is not one JSON value -- a JSONL log, a log
line with a prefix -- is also read through them (`\/` -> `/`, `\u0026` -> `&`, `\u003d` -> `=`, ...), so
`pgsql:\/\/user:pw@...` and `?q=1\u0026api_key=...` are read as written; the mask maps what it finds back onto the
escaped text. The view decodes each string escape (`\"`, `\'`, `\\`, `\n`, `\r`, `\t`, `\/` and
`\uXXXX`) and is taken again over its own result, up to three levels, so a prefixed literal written inside JSON
(`@\"...\"`, `r\"...\"`) and JSON encoded twice (a JSON string holding JSON text) are read as written.
The hold, the mask and the leak check read one canonical set of views of each string
(`egress_shapes.canonical_views`, the same module in both trees): the text as written, its line endings
normalised (CRLF and a bare CR read as LF), and each escape level decoded (up to three), each with a map back to
the original characters. A shape found in any view is masked in the original. The views also read each line
without its decoration and trailing blanks -- `cat -n` and the Read tool's `12→` numbering, a diff's `+` / `-`,
a `> ` quote, a `docker build` step (`Step 4/9 : `) or a BuildKit step (`#5 [3/6] `) -- and the text with its HTML
character references (`&quot;`, `&#34;`) and its percent-encoding (`%22`, `%3D`, two or more) decoded.

**The mask is best-effort, and it fails closed.** Like the filter, the mask recognises the shapes in the
table below and nothing else. Within that, one rule does not depend on finding the exact end of a value: when a
credential's value is quoted, escaped (`"...\"..."`), carries a string prefix (`@"..."`, `r"..."`), is cut off
before its closing quote or tag, or was found only through an unescaped view of the text (escaped or
double-escaped JSON), the mask replaces everything from the start of the value to the end of its logical line --
the next CR, LF, or escaped `\r` / `\n`. The rule is the same for an unquoted value, and only a CLEANLY
quoted one stops early: one quote character at each end, no quote, backslash or line break inside, and nothing
after the closing quote but spaces and the end of the line, `,`, `;`, `)`, `]`, `}` or a comment. That value is
masked to its closing quote (`password = "..."  # rotate yearly` keeps the comment); anything else goes to the
end of the line, with the same extent under LF, CRLF, a bare CR and their escapes. The rest of that line is lost to the cloud model; the credential is not
sent. And the leak check refuses a payload in which value text is still glued to a placeholder -- eight or more
value characters directly after it, or after one quote, the sign that a mask stopped inside a value -- as it
refuses a key body after a PEM placeholder or base64 after a BEARER placeholder, a KEYVALUE placeholder
followed by punctuation and more value characters, a DBURL placeholder followed by a second `...@` before the
host, and a BEARER placeholder followed by `:` or `%`. A provider token cut off by a truncation -- the text
ends inside it, or the next line is a `[... truncated ...]` marker -- is held and masked from its prefix when what
is left reads as key material (a digit, or both cases; `AKIA` / `ASIA` and Twilio `SK` by their charset), and an
element cut off inside its closing tag (`<password>...</pa`) is read as unterminated. The generated matrix
found three more cut-off shapes, held and masked at a cut (the text ends, or a truncation line
follows): a `Bearer` token shorter than its usual minimum, a connection URL cut before `@host` whose "port" is not
a number, and a quoted command-line flag value (`--api-key "...`) with no closing quote. A credential the
patterns do not recognise at all is neither held nor masked (see Known misses).

**Known misses** (pinned by `test_known_misses_are_what_the_readme_says` and
`test_rc5_known_misses`): a home-relative path (`~/notes/...`), a path under `/root/`, a Windows
path outside `\Users\` (`D:\Projects\...`) -- none of these names a person, and holding them
would 503 ordinary shell questions; an unquoted literal shaped like an identifier
(`DB_PASSWORD=my_pass_1`), which reads as code; a hex key with no credential word in the 64 characters
before it on its line (it looks exactly like a digest -- `api key <hex>` or `api_key=...` holds); a provider key written with a zero-width or full-width character inside it (an assignment such as `password=...` still holds, with those characters in its value); a password in a connection URL that itself
contains `/`; a short command-line flag (`mysql -p...`); a
credential in a sentence with no assignment ("the password is hunter2"); a YAML block scalar
(`password: |` with the value on the next line); PowerShell `ConvertTo-SecureString "..."`; a
Java-style setter (`setPassword("...")`); a Python tuple (`('password', '...')`); a `Cookie:` header;
a Docker `"auth"` value that is not base64; an unquoted password after `:` that is itself a CamelCase
pair of words (`password: CorrectHorse`), which reads as a type annotation; a credential split across two
content parts; and `.netrc`
lines with no `machine` line before them (pinned by `test_rc7_known_misses`); a credential in a CSV or
markdown-table column, a YAML anchor value (`password: &pw ...`), `redis-cli -a <password>` and an htpasswd
bcrypt line (pinned by `test_known_miss_pinned` and `test_rc9_unclaimed_rows_pinned`); Terraform's
`variable "db_password" { default = "..." }` (the key is `default`), `gh secret set NAME --body "..."` and an
unquoted value with a space in it after `:` (`password: two words` reads as prose) (pinned by
`test_rc11_known_misses_pinned`); a JWT cut off inside its payload -- two segments and no signature is
what the JWT row excludes (pinned in `KNOWN_CELL_MISSES` of `test_rc12_generated_matrix.py`); a literal that
follows a reference in a fallback expression (`process.env.API_KEY || "..."`, `token ?? "..."`), which reads as
code; an UNQUOTED value followed by a remark on its line (`password = value (old)`), which reads as a call; and line
numbering other than `cat -n`'s tab and the Read tool's arrow (`12: ENV API_TOKEN ...`) (pinned by
`test_rc13_known_misses_pinned`); a Kubernetes container env entry (`- name: DB_PASSWORD` with `value: ...` on the next line), Windows `setx API_TOKEN ...` and a .NET `<add key="password" value="..."/>` element (pinned by `test_rc14_known_misses_pinned`); and a bracketed UNQUOTED value that ends at its closing bracket, or chains straight on as code (three classes, decided in the closer matrix below; pinned by `test_rc16_known_miss_pinned`, `test_rc17_agy_fixes`, `test_rc18_closer_matrix` and `test_rc19_closer_chain`). Put such values in `BIFROST_PRIVACY_TERMS` if they matter to you. **Known false positives**: an address on a domain
the filter cannot tell from a real one (`foo@bar.baz`), a four-part version written without an
operator or a `v`, container or cluster addresses (Docker's and Kubernetes' default ranges), which
are private addresses, and a pagination cursor named like a token (`nextPageToken: "CAoQAA"`).

**The closer matrix** (rc18, extended in rc19; `egress_shapes._closer_tail_is_code`). An unquoted value such as `password=Winter(2026)...`
is read as code, not as a credential, only if what follows its closing bracket is something real code puts there. The
cells are decided and pinned by `test_rc18_closer_matrix` (each printable ASCII character after `)` and `]`, and each
character after `. , ; : ?`, over a credential-shaped tail) and `test_rc19_closer_chain` (chained brackets, the end cells, `?.`):

| after the closer `)` or `]` | read as | note |
|---|---|---|
| the end of the value, whitespace, or punctuation without an ASCII letter or digit (`.` `,` `;` `:` `?` `?;` `?.` and any other punctuation character) | code | **known miss A**: a password that ends at its closing bracket (`Winter(2026)`, `Winter(2026).`, `Winter(2026),`, `Winter(2026);`, `Winter(2026):`, `Winter(2026)?`, `Winter(2026)?;`, `Winter(2026)?.`, `Winter(2026)!`): the value group stops before the punctuation |
| `(` or `[` (a chained call or subscript) that closes in the value | code, unless its contents hold a run of 6 or more word characters that is not a member name or a number; what follows its own closer is read by these same rows, chain after chain | **known miss B**: short or word-like contents (`Winter(2026)(x)`, `Pw(1)[ab]`) |
| `(` or `[` that does not close in the value, or closes with the other kind of bracket (`Winter(2026)(x`, `Winter(2026)(x]`) | credential | rc19; `Winter(2026)(x` |
| a chained bracket, then what is not code (`Winter(2026)(>)Qz9vN2pLk9Rt4WmB`, `Winter(2026)[>]Qz9v...`, `(x)(y)_Qz9v...`) | credential | rc19: the rows of this table apply again after the chained closer |
| `.` or `?.` + a member name | code when the name is words: snake_case, camelCase or PascalCase of at most 4 words, or UPPER_SNAKE, without a digit (`.strip()`, `.json`, `.value`, `?.value`, `.ToString()`, a dotted chain) | **known miss C**: a password whose tail is such a word (`Winter(2026).summer`, `Winter(2026)?.summer`) |
| `.` or `?.` + anything else (a digit, a quote, a long mixed-case or digit run) | credential | `Winter(2026).Qz9vN2pLk9Rt4WmB`, `?.Qz9v...`, `.sha256(x)`, `.2026`, `?.2026` |
| `,` `;` `:` + the end or whitespace | code | `f(a), f(b)`, `lookup(x);`, `arr[0]:`; a password that ends there is class A |
| `,` `;` `:` glued to an ASCII letter or digit run | credential | `Winter(2026),Qz9vN2pLk9Rt4WmB`, also `,strip`, `;5` |
| `?` + the end, whitespace, `;` or `.` | code | Rust's `?` and `?.`: `vault.read(k).await?;`; a password that ends there is class A |
| `?` glued to an ASCII letter or digit run, or `?;` or `?.` + a non-member run (rc19, from the agy review of rc18) | credential | `Winter(2026)?Qz9vN2pLk9Rt4WmB`, `Winter(2026)?;Qz9v...`, `Winter(2026)?.Qz9v...`, `Winter(2026)??Qz9v...` |
| any other printable character (`_ $ - = + ~ / @ < > ! # % ^ & * \| { }` a quote, a backslash or a backtick) with a letter or digit after it, a letter, a digit, or `)` `]` | credential | `}` is not code at all; `<` `>` `+` over-mask compact code (`f(x)+g(y)`), the safe direction |

The member-name test is the module's own variable-name shape (`_KV_IDENT`: snake_case or camelCase) plus PascalCase; there
is no second entropy test. Where a row says "glued", an ASCII letter or digit follows in the same run of non-blank characters;
punctuation alone after the closer is class A. Known misses A, B and C are the cells left as code that a password could
also take: A is a password that ends at its closing bracket, followed by whitespace or by punctuation without an ASCII letter or
digit (`.` `,` `;` `:` `?` `?;` `?.` and the other punctuation characters); B is a chained `(` or `[` that closes in the value
with short or word-like contents (`Winter(2026)(x)`); C is a member name after `.` or `?.` (`Winter(2026).summer`,
`Winter(2026)?.summer`). Each code row of the table above is one of the three, or real code that a password does not look like.

The published source also MASKS the credential kinds (`SECRET`, `KEYVALUE` values, `AUTHHEADER`,
`BEARER`, `PEM`, `DBURL` passwords, `JWT`, `HEXSECRET`) in each request it does send to a cloud
tier -- the same definitions the hold uses (`egress_shapes.py`), in each string the hold reads:
content of any shape, nested tool results, tool-call arguments as a string or an object, message
`name`, and the tool definitions, and JSON object pairs, whose value is replaced and key kept.
Each shape is decided against the original text before anything is replaced. The mask reads the same
shapes as the hold, carries a quoted, escaped or truncated value to the end of its line (above), and the
leak check refuses a recognised credential the mask left -- all of it best-effort detection, not a guarantee. That matters when a request is allowed out by `X-Bifrost-Egress: cloud`,
an exempt source, or `BIFROST_PRIVACY_FILTER=off`. The image has no mask: a credential holds the
request instead (with the leak check on, even for an exempt source or with the filter off).

> **Read this before upgrading.** In the default `WORKSHOP` mode the image's COMPLEX and
> FRONTIER cascades contain **only** a cloud tier (`3-claude`). So in those bands a held request
> has no local tier left and is answered **503**, not served locally. If a COMPLEX or FRONTIER
> caller must keep working when it sends such material, add a local tier to that band's cascade
> in `config.py`, exempt the caller (below), or turn the filter off.

| variable | effect | default |
|---|---|---|
| `BIFROST_PRIVACY_FILTER` | `off` disables the filter (the header still works) | on |
| `BIFROST_PRIVACY_TERMS` | comma list of your own private words (hostnames, user and project names), matched case-insensitively as whole words | unset (none) |
| `BIFROST_PRIVACY_EXEMPT_SOURCES` | comma list of `X-Bifrost-Source` values the filter skips (the leak check still applies) | unset (none exempt) |
| `BIFROST_EGRESS_LEAK_ENFORCE` | `0` turns the leak check's refusal into a log line -- except for a payload the router cannot read (`SCAN_ERROR`), which is held either way | `1` (refuse) |

Put your terms in the deployment environment, not in a file in this repository. The filter reads
each string anywhere in a message -- content of any shape, nested tool results, tool-call
arguments as a string or an object -- and the tool definitions; a message it cannot read (for
example one that is not a JSON object) is held as `SCAN_ERROR`, not passed.

**The headers are caller hints, not credentials.** `X-Bifrost-Source` and `X-Bifrost-Egress`
are set by whoever sends the request, and the router does not authenticate them. Any client
that can reach the router can claim an exempt source, so `BIFROST_PRIVACY_EXEMPT_SOURCES` is
a convenience for trusted callers on a network you control, not a security boundary. The
`local` directive is safe to trust because it only ever removes cloud tiers.

The published source also honours `X-Bifrost-Egress: cloud` on a request that names a cloud tier
**directly** -- with `X-Tier-Override` or with a model alias for a cloud tier: it skips the filter
for that one request ("I mean it"); the mask above still applies. It is just as unauthenticated as
the other headers, and it does not skip the mask or the leak check. On any other request `cloud`
means "no directive" and the filter decides. The image does not implement it.

**What counts as a cloud tier.** The published source: a `3-*` tier, one flagged
`escalation_only`, or one whose `fleet_config.json` entry says `machine: "cloud"` or a hosted
backend `type` (`anthropic`). The image: any tier whose backend is not `ollama`. An ollama backend
on a remote host, or an ollama `:cloud` model, therefore counts as local in the image; give such a
tier a `3-*` name or keep it out of bands that must stay on your machine.

### Thinking control for local reasoning models (v1.1)

A request may carry `"thinking": true` or `"thinking": false`. Only a JSON boolean counts. A
tier opts in by adding `"thinking": True` (the model can reason; off unless the caller asks)
or `"thinking": False` (off) to its `TIER_BACKENDS` entry in `config.py`. A request
that sends a think value goes to ollama's native `/api/chat`, because the OpenAI-compatible
endpoint ignores the field. Tiers without the key behave exactly as before v1.1, unless the caller
sends an explicit `"thinking": false`.

On that native path only: if a reasoning model spends its whole reply on thinking and then
stops, that text is returned as the answer, the same way with and without streaming, and not
when the model was cut off by the token limit. A request that sends no thinking value to a tier
that declares none still takes the pre-1.1 `/v1` path, where this promotion does not happen. No
tier in the shipped `config.py` declares `thinking`, so out of the box promotion applies only to
requests that send the field.

gpt-oss models are the exception to "an explicit `false` is sent": their template cannot turn
reasoning off, and `think: false` makes them return an empty answer, so the router omits it for
any model whose name contains `gpt-oss` and sends `think: true` only when the caller asks and
the tier declares `"thinking": True`.

| variable | effect | default |
|---|---|---|
| `BIFROST_THINK_OMIT_MODELS` | comma list of model-name substrings whose template ignores `think=False`; for these the router's default omits the field (an explicit caller `false` is still sent) | unset (none) |

On the native path a message whose `content` is a list of parts is converted to ollama's form
(text parts joined, `data:` URL images passed as `images`; an image given by remote URL is
dropped, since ollama cannot fetch it), and `finish_reason` is `length` when ollama reports a
token-limit stop and `stop` otherwise.

### Upgrading from 1.1

v1.2.0 adds no feature and no configuration. Two behaviors change; the full list is in
[RELEASE-NOTES-v1.2.md](RELEASE-NOTES-v1.2.md).

1. **Classifier banding.** The multi-step indicators match whole words and list items, in both
   trees. `then` no longer scores inside "authentication", `stage` inside "backstage", and `1.`, `2.`,
   `3.` no longer score inside "HTTP/1.1", "1.5" or "3.12". A prompt that contained one of those
   can land in a lower band, and so on a different tier, than under v1.1 (fewer COMPLEX). If you
   pinned a band for a prompt shape, re-check it. The looser matches that remain (for example
   "Python 3.x" and a sentence that ends in "2.") are listed in the release notes.
2. **An empty non-streaming reply at `length`** (published source). A non-streaming reply that stops at
   `finish_reason: "length"` while the model was still reasoning now has empty `content`; v1.1 put the
   reasoning side channel there. The streaming path already behaved this way. Raise `max_tokens` or
   read `finish_reason`.

The TWO_PASS cloud review now also refuses while the shared cloud breaker is open and feeds the breaker
with its result; the privacy filter, the egress shapes and the offline guard are unchanged from v1.1.0.
The Known misses above are v1.1's, unchanged.

### Upgrading from an untagged `main` checkout (pre-1.1)

v1.1.0 is the first tagged release; there is no tagged 1.0. If you deployed an earlier checkout of
`main` -- "v1.0" in these notes -- read this first. Four behaviours change with no new
configuration:

1. **COMPLEX requests now go to Claude, a paid tier, in three modes.** In the image's
   `WORKSHOP` (the default), `CLOUD_PLUS` and `CLOUD_ONLY` modes the COMPLEX cascade was
   `3-gemini` (Gemini 2.5 Flash). `3-gemini` is retired, and the cascade is now `3-claude`
   (`claude-sonnet-4-5`), the tier FRONTIER already used; the TWO_PASS reviewer for COMPLEX
   follows it. Claude is billed per token at a higher rate than Gemini Flash.
   - **A deployment with only a Gemini key** (no `ANTHROPIC_API_KEY`) now fails each COMPLEX
     request in those modes where v1.0 answered it. Either set `ANTHROPIC_API_KEY`, or restore
     Gemini: add a `T3_GEMINI` entry back to `TIER_BACKENDS` in `services/router/config.py`
     (`type: openai_compat`, `provider: gemini`, `model: gemini-2.5-flash`) and put `Tier.T3_GEMINI`
     back at the head of those modes' COMPLEX cascades. It is still treated as a cloud tier, so
     the privacy hold covers it.
2. **A request the filter holds, or sent with `X-Bifrost-Egress: local`, is not sent to a cloud
   tier** on the tested paths (see "What is guaranteed, and what is detection"). In `WORKSHOP` the image's COMPLEX and FRONTIER cascades contain only
   `3-claude`, so such a request in those bands is answered **503
   `EGRESS_HOLD_NO_LOCAL_TIER`** where v1.0 sent it to the cloud. See "Keeping private requests
   local" above for what counts and for the three ways to keep those callers working.
3. **TWO_PASS replies end with the backend's real `finish_reason`** (`length` when the draft or
   the review hit `max_tokens`) instead of a fixed `stop`.
4. **A credential the patterns recognise is refused at the cloud boundary** (the leak check, on by
   default). In the image that includes requests from an exempt source and requests with the filter
   off; in the published source, recognised credentials are masked and anything recognised that is
   left is refused. This is detection, not a guarantee: use `X-Bifrost-Egress: local` or an offline
   mode for data that must not leave. Set `BIFROST_EGRESS_LEAK_ENFORCE=0`
   to log instead of refuse.

In the published source (`harness/router/`), also:

- **The same move to paid Claude.** Its COMPLEX TWO_PASS reviewer (`review_prompts.py`) moves from
  Gemini to Claude (paid), and its `CLOUD_PLUS` and `CLOUD_ONLY` COMPLEX cascades (`config.py`)
  no longer start with `3-gemini`: they begin with the next tier already listed, `3-synthesis`,
  then `3-coder-super`. A source deployment that relied on Gemini for COMPLEX reviews needs
  `ANTHROPIC_API_KEY`, or `3-gemini` restored in `fleet_config.json`, `config.py`'s cascades and
  `review_prompts.py`'s `BAND_PROVIDER_MAP`.
- A request that names a tier directly (alias or `X-Tier-Override`) no longer takes TWO_PASS, which
  used to replace the named tier with its own draft tier and a cloud reviewer.
- `bifrost-gemini` is no longer advertised (naming it is a 400 `model_not_found`;
  `X-Tier-Override: 3-gemini` is a 400 `tier_retired`).

### What you need

- Docker with Compose **v2.24 or newer** -- `compose.yaml` uses `env_file: required: false`.
- An **ollama you already run**, reachable from this host.
- The four runtime JSON files in `deploy/config/`, as files: copy the `.example.json` placeholders.
  The image does not read them; Compose mounts them.

### Environment

Nine endpoints, all defined in `shared/resolver.py`, which is the only place they are
resolved. The names below are read out of that registry and out of the two generated example
files -- none is invented here.

| registry name | variable | capability | listens on | loopback example |
|---|---|---|---|---|
| `router` | `RAMEAU_ROUTER_URL` | core -- the router's own base, for clients and self-checks | 8080 | `http://127.0.0.1:8080` |
| `router_chat` | `RAMEAU_ROUTER_CHAT_URL` | core -- the full chat-completions URL | 8080 | `http://127.0.0.1:8080/v1/chat/completions` |
| `router_health` | `RAMEAU_ROUTER_HEALTH_URL` | core -- readiness probe target | 8080 | `http://127.0.0.1:8080/health` |
| `ollama` | `RAMEAU_OLLAMA_URL` | core -- the local inference backend | 11434 | `http://127.0.0.1:11434` |
| `embed` | `RAMEAU_EMBED_URL` | embeddings | 11434 | `http://127.0.0.1:11436` |
| `kb` | `RAMEAU_KB_URL` | retrieval | 8090 | `http://127.0.0.1:8091` |
| `arbiter` | `RAMEAU_ARBITER_URL` | arbitration | 8082 | `http://127.0.0.1:8082` |
| `broadcaster` | `RAMEAU_BROADCASTER_URL` | observability | 8090 | `http://127.0.0.1:8092` |
| `search` | `RAMEAU_SEARCH_URL` | search | 8080 | `http://127.0.0.1:8888` |

Four of those nine need no action under Compose: `compose.yaml` sets the router's own three
to `http://router:8080...` itself, and `RAMEAU_OLLAMA_URL` is the one value you must supply.

**`RAMEAU_OLLAMA_URL` is required and has no default.** It is declared
`${RAMEAU_OLLAMA_URL:?...}`, so Compose refuses to *interpolate the file* without it -- which
means `up`, `build`, `config` and `ps` all stop with the registry's own message, not just
`up`. There is no default because each plausible default is wrong: inside a container,
loopback is the container. On Docker Desktop, and on Linux given the `extra_hosts` above,
`http://host.docker.internal:11434` reaches an ollama on the host.

The other five -- `embed`, `kb`, `arbiter`, `broadcaster`, `search` -- are optional, and a
blank value counts as unset rather than as a misconfiguration. Each one's `required_for` tag
in the registry records which capability it unlocks.

**Where to put the values, and it is two places.** The split is not elegant and it is not
avoidable, so it is stated rather than smoothed over. Measured with `docker compose config`
on 2026-11-02, Compose v5.6.1.

**The five optional endpoints go in `deploy/profiles/compose.env`** -- `RAMEAU_EMBED_URL`,
`RAMEAU_ARBITER_URL`, `RAMEAU_KB_URL`, `RAMEAU_BROADCASTER_URL`, `RAMEAU_SEARCH_URL`. That is
what `deploy/README.md` step 1 has told you to do from the start, and as of this change it is also
what works. For these five the shell and `deploy/.env` do **not** reach the router.

**`RAMEAU_OLLAMA_URL` goes in the shell or in `deploy/.env`** -- and *not* in
`profiles/compose.env`, which is read too late for it:

```
cd deploy
printf 'RAMEAU_OLLAMA_URL=http://host.docker.internal:11434\n' > .env   # .gitignore covers it
```

It is declared `${RAMEAU_OLLAMA_URL:?...}`, and `:?` is resolved at *interpolation* time,
before any `env_file` is read. Putting it in `profiles/compose.env` leaves Compose still
refusing, with the registry's own message -- which now names the right file.

**Why the five moved.** Until this change they were re-declared under the router's
`environment:` key as `${VAR:-}`, and `environment:` outranks `env_file:`. With nothing in
the interpolation environment each one resolved to the **empty string** and overrode what
the operator had written, and because the resolver treats empty as unset the router then
reported them as not configured. Nothing failed: the stack came up, `config` parsed, and the
endpoints were simply absent. Three forms were measured, and only one lets the file through:

| form under `environment:` | shell unset | shell set |
|---|---|---|
| `VAR: ${VAR:-}` | `""` -- **overrides the file** | shell wins |
| `- VAR` (list form) | `null` -- **also overrides it** | shell wins |
| not declared at all | the file's value reaches the router | the file still wins |

There is no form that takes the file as a *fallback* under a shell override; one source has
to win, and for these five it is the operator's own file. The router's own three URLs stay
hardcoded in `compose.yaml` and deliberately keep overriding the file, because the file
addresses the router by service name on a port a host-side example may have carried over.
CI asserts all of this directly -- it writes a sentinel into `profiles/compose.env` and
requires it to survive into the router's resolved environment.

### Runtime config

```
mkdir -p config
cp <the four>.example.json config/   # then drop the .example from each name
```

The four are `fleet_config.json`, `capability_registry.json`, `capability_profiles.json` and
`bifrost_shell_policy.json`. The published source reads each as
`Path(__file__).parent / "<name>.json"` (the image reads none of them), so `compose.yaml` mounts them one file at a time to
exact paths rather than mounting a directory -- a directory mounted onto `/app` would shadow
the application code. They are mounted read-only, so the container does not drift from what you
edited; in the published source `fleet_config.json` re-reads on mtime change, so editing it
re-tiers a **running** router with no restart.

The `.example.json` sources exist, and **each is a placeholder rather than a derived schema.**
They carry `_`-prefixed prose keys naming what this repository establishes about the file and
what it does not; no field of any of the four is reproduced, because nothing here shows one.
Copying them gives the bind mounts real files — which is worth having, since Docker creates an
empty *directory* at a missing bind source and the resulting `IsADirectoryError` surfaces far
from its cause — but it will not start the router. The schemas arrive with step 4 above.

### The command sequence

```
cd deploy
docker compose up --build
```

and with the no-egress overlay:

```
cd deploy
docker compose -f compose.yaml -f compose.no-egress.yaml up --build
```

Neither example env file should be hand-edited. Regenerate both:

```
python shared/resolver.py --write-examples
```

That writes bytes rather than printing for a shell to redirect. The redirect forms
(`--env-example`, `--compose-example`) still exist, but on Windows Python's text-mode stdout
emits CRLF under any shell, so the content comes out right and the bytes wrong -- and
the test that compares file to generator then fails for a reason with no visible cause.

### How the no-egress profile differs

It is an overlay, applied on top of `compose.yaml`, and it changes exactly one thing: the
`rameau` network becomes `internal: true`. That removes the network's gateway, so containers
on it have no route off the host -- no internet, no LAN, no DNS beyond Docker's embedded
resolver -- enforced by the network stack rather than by anything the application promises.

It is an overlay rather than a Compose `profiles:` key because `profiles:` selects which
*services* run and cannot change a network's properties. Expressing it as a profile would
mean a second copy of each service on a second network, and two definitions of one service
drift.

Three limits, stated because they are otherwise assumed to be covered:

1. It constrains **egress from this network only**. A published port still accepts inbound
   traffic from the host, which is why those bindings are 127.0.0.1.
2. It does **not** isolate the services from each other. Everything on `rameau` can still
   reach everything else on `rameau`, on any port. Compose has no NetworkPolicy, so this is
   not the equivalent of the private deployment's NetworkPolicy objects.
3. `host.docker.internal` still **resolves**, and the route to the gateway is gone -- so a
   host-boundary endpoint times out rather than refusing, because there is no gateway to send
   a reset.

The consequence to plan for: because inference lives on the host, **generation will fail
under this overlay**. That is the useful result -- it demonstrates the router has no route
out. If you need generation to work as well, put a backend on the network yourself and point
`RAMEAU_OLLAMA_URL` at it by service name. What this overlay must not become is a quiet
re-opening of egress because generation failed.

### Accepting a build: do not stop at a health check

The stack defines **no healthcheck**, deliberately rather than by omission, and `/status`
returning 200 is not sufficient evidence that a build is good.

`bifrost_delegate.py` is read off disk with `ast` and is imported by nothing. A build context
computed from an import closure therefore drops it -- after which the tool loop refuses
**each delegated leaf**, fail-closed, while `/health` still answers 200. A healthcheck on
health would read green on exactly that failure and declare the container ready. So the
acceptance test has to **exercise one delegated leaf**; anything less tests that the process
started.

**That criterion is SUSPENDED as of 2026-11-02, and the paragraph above is about an artefact
this release does not ship.** A measurement of the router source ruled into scope finds no
`bifrost_delegate.py`, no tool loop and no function-calling surface, against a positive
control in the same sweep. So there is no delegated leaf to exercise — and the insufficiency
runs the other way: four of the five requirements resolve at module scope and the fifth
cannot be absent from a serving process, so for the ruled scope a 200 *does* discharge the
manifest question. RELEASE-SCOPE.md carries the measurement, a staged replacement that tests
what a 200 genuinely does not prove, and the scope ruling this waits on.

Note also that `/health` returns 200 whether the backends are up or down -- **the verdict is
in the body.** A caller that reads the status code (`curl -f`, a container healthcheck) reads
green while generation is failing. For liveness only, the application serves `/livez`.

### What works today, and what is blocked

The `config` rows were measured on 2026-11-02 on Docker 29.4.2 / Compose v5.1.3; the build and
test rows are what CI runs on each push.

| step | state |
|---|---|
| `python -m pytest` (the whole suite) | **works.** CI runs it on each push with `.env.example` sourced; the count is in the run's log. |
| `python -m pytest shared/test_resolver.py` | **works.** 87 passed when last measured alone. |
| `python shared/resolver.py --write-examples` | **works.** Regenerates both example env files, and CI regenerates-and-diffs to keep that true. |
| `docker compose -f deploy/compose.yaml config` | **works.** Parses and resolves all three services, with `RAMEAU_OLLAMA_URL` set. |
| `docker compose -f deploy/compose.yaml -f deploy/compose.no-egress.yaml config` | **works.** Parses and resolves. |
| the same, with `RAMEAU_OLLAMA_URL` unset | **fails, correctly.** `required variable RAMEAU_OLLAMA_URL is missing a value`. This is the designed behavior and CI asserts it. |
| `docker compose build` | **works.** All three images build on the runner. |
| `docker compose up` | **the router starts** and answers `/health` without the four runtime JSON files (reviewed on 2026-12-02 with `--network none`); generation needs a reachable ollama. The files must exist for Compose's bind mounts; `shell-mcp` needs a bearer token you generate. |
| copying the four runtime JSON files | **works.** `deploy/config/*.example.json` are placeholders; the image does not read them. |

## Provenance, stated plainly

RAMEAU is the public, feature-limited release of a routing layer that runs on a private
multi-host setup. The private deployment is not published and its history is not this
repository's history: this tree is assembled from an allowlisted, credential-scrubbed
subset, and its git history begins at that assembled state.

A claim this README makes about behaviour should be in the code in this repository; one found
to be false is corrected or removed. `tools/check_claims.py` (CI) holds the safety claims to tests:
a sentence with an absolute word, or one that says what does or does not leave the machine, must be
registered with a test. Measured figures carry the configuration they were measured on.

## Contributing

Not open for contributions yet. [SECURITY.md](SECURITY.md) describes how to
report a vulnerability, which is in scope now.
