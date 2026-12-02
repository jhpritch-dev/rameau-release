# RAMEAU

A tier-routing layer for local language models. RAMEAU puts an OpenAI-compatible endpoint
in front of several locally hosted models of different sizes, classifies each incoming
request, and routes it to the smallest tier that can answer it -- falling through a cascade
when a tier is unavailable.

**Status: v1.1.0 is the first tagged release.** There was no tagged 1.0: "v1.0" in these
documents means the untagged `main` before v1.1, and "v0.1" names the assembly scope in
RELEASE-SCOPE.md that the source landed under. Three build contexts exist --
`services/router/` (18 tracked files, 17 of them in the image: its test directory is
dockerignored), `services/portal/` (28) and `services/shell-mcp/` (2) -- alongside the test
harness under `harness/`. See [RELEASE-SCOPE.md](RELEASE-SCOPE.md) for what that scope does
and does not contain, and why the repository was assembled in this order, and
[RELEASE-NOTES-v1.1.md](RELEASE-NOTES-v1.1.md) for what v1.1.0 adds and changes.

**All three images build.** This sentence replaces "neither image has yet been observed to
build", which was true when it was written and is the kind of claim this file retires by
citing a run rather than by deleting. Measured on the CI runner at `30ba18d`, every job
green:

| image | build context | image |
|---|---|---|
| `rameau/router` | 145.29 kB | 181 MB |
| `rameau/portal` | 862.58 kB | 70.1 MB |
| `rameau/shell-mcp` | 15.41 kB | 324 MB |

Those are the runner's own `transferring context` figures, not a local measurement. The
distinction is not pedantry: this tree is assembled on Windows, where a CRLF checkout of an
LF blob is larger than the blob, and the router context measures 145.80 kB locally against
145.29 kB on Linux. The portal's figure is identical on both because its bulk is woff2.

**Can you run it today? Closer, and the remaining gap is configuration rather than code.**
The stack builds and parses; what it cannot do is start without the four runtime JSON files,
whose schemas this repository does not contain -- see
[deploy/README.md](deploy/README.md#one-thing-is-still-not-ready). `shell-mcp` additionally
refuses to start without a bearer token, by design rather than by omission.

What IS measured today: **2,156 tests pass** against the harness (116 test files, 0 failures,
0 errors), the credential scanner reads clean over all 358 tracked files with a planted
address and a planted user-home path both caught first, all three images build, and the
Compose stack parses with three services.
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

**`shared/resolver.py` -- the one real module (654 lines, stdlib only).** Every endpoint in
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
  rule is shape-based (four fields, at least one real octet, every non-octet field at most
  two characters) and its blind spots are written down in the docstring rather than left to
  be discovered -- `1.2.3.foo` and `x.x.x.x` pass, and the module says why.
- **An empty value counts as unset.** Compose's `env_file` injects every key in the file, so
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

They cover the resolution rules above, every shape of redaction the archive used, the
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
every endpoint at nothing. CI regenerates both and diffs them against what is checked in, so
"generated from the registry" is a gate rather than a header comment.

**`.github/workflows/ci.yml` -- the CI gate.** Six jobs. The secret scan runs gitleaks over
every object in the full history -- not the working tree, which needs `--no-git` and is the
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
"skipped" can never be what a broken checkout looks like. Every build step is written to pass on an
empty tree and to start doing real work the moment source appears, so the gate never has to be
switched on later.

**The step-4 preflight** is the fourth job, and it exists because `RELEASE-SCOPE.md` had
accumulated a page of obligations on the moment the source lands -- each measured, each
correct, and each enforced by nothing but a reader remembering them. It asserts them in one
place: that both ignore files sit where Docker actually reads one, that no GPL `.jar` or model
weight is tracked, that `NOTICE` appears the moment any font does, and that every tracked file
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
its arm, which set equality cannot see, and they never go red on growth.

**`tools/ci/arms.sh` -- the failing arm for every gate, committed and run.** One command,
70 arms, under a minute, and the `arms` job runs it on every push: the census proves every
matcher *has* an arm, and only running them proves the arm still fires. Each clones this
repository, mutates the clone, runs one CI step against it and requires the check to catch the
mutation. A mutation that itself fails is reported as such rather than scored as a pass --
which is how a `git add` silently refused by `.gitignore` was caught reading green. The seven
step-4 obligations that need an assembled source tree are armed against a planted stub, so the
preflight reports them as *deferred with their arms already written* rather than merely
deferred.

**Every pattern-based matcher in CI has a planted positive and a planted near-miss**, and each
reports by name. Three times a check here has printed a clean verdict because its matcher could
not match its subject -- most recently the preflight's own flat-module `find`, where `*`
crossing a `/` in a `-path` glob made the most valuable assertion in the job inert on the day
it merged. An empty result is not an absence, and a matcher that flags *everything* prints
`control ok` exactly as loudly as one that flags nothing, so each of the **thirty-four** is
exercised both ways: the regexes, the `find` and `git ls-files` patterns, the `jq` selectors,
`grep`'s three-way exit, and the violation counter against sets of known size. The plants run on every
push whether or not a source tree exists, against trees built and discarded in the step.
Among them the `images` job builds a **planted build context** against each
`Dockerfile.dockerignore` and compares the transferred file list exactly -- which is how the
credential block in both files was found to be matched against a single path segment, so that
`backends/.env` and `public/leak.key` reached the context while a block headed "never, under
any circumstances" said nothing about either. Both now carry `**/`. See `RELEASE-SCOPE.md`.

**`tools/git-hooks/pre-push` -- the fail-closed local secret gate.** GitHub secret scanning
and push protection are enabled on this repository (since 2026-12-01, when it went public).
Push protection only knows provider token formats, and CI only runs after a push has landed,
by which point rotation rather than deletion is the remedy -- so the hook keeps a
block-before-it-leaves gate locally, with gitleaks' wider rule set. It runs the same generated-canary control, scans
local history as the gate, and scans the working tree as an **advisory** pass -- advisory
because `--no-git` also reads untracked and gitignored files, so a local `.env` would
otherwise refuse every push, and a gate people turn off protects nothing. Install it with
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

**Where the assembly order stands.** RELEASE-SCOPE.md marks each of its six steps itself
(steps 1-4 done, step 5 substantially done) -- read it there, not here. The list below was
written when only step 1 was done and is kept as the record of what the remaining steps were:

2. **The allowlist.** An explicit, mechanically generated list of which paths from the
   private archive enter this tree. The census of 2026-10-27 selected **282 of 7,009 source
   paths, 3,757,558 bytes**: 200 straight byte copies, 68 needing the resolver sweep, 7
   derived as `.example` files, 7 needing documentation scrubbing. Twenty paths remain
   undecided and are triaged separately.
3. **The credential scrub.** Removal verified by more than one independent scanner, over
   both the working tree and the full history of the source archive. **This step gates
   everything after it: step 4 does not begin until step 3 reads clean.** The reason is in
   RELEASE-SCOPE.md and is not negotiable -- a credential committed to a private repository
   has still left the machine it was on, and no later rewrite un-sends it.
4. **The source lands,** assembled from the allowlist into a history that begins here.
5. **Containerization.** The Compose stack and the offline profile. The files in `deploy/`
   are written against the source that has not arrived; this step is what makes them build.
6. **Hardening and release.** Documentation, an independent final scan, then the tag.

### Four open scope questions

RELEASE-SCOPE.md records these as unresolved, and they are listed here rather than left in
one document because they decide what the stack contains. John's ruling of 2026-10-27
covered two of six families -- the portal and autopilot both stay in -- and did not extend
to the other four:

| open item | the problem |
|---|---|
| `igor_tool_loop.py` | selected by the census; named by neither the in-scope nor the cut table |
| `bifrost_delegate.py` | same gap, and the module the acceptance test exists for (see below) |
| the decomposer (4 paths) | same gap |
| `docker/shell-mcp/` (6 paths) | **a live contradiction**: the cut list names "the agent sandbox" by name, and six shell-mcp paths are selected anyway |

A gap and a contradiction are different defects. A contradiction announces itself -- two
parts of one document disagree and a reader can cite either. A gap does not, which makes it
the worse of the two.

### A required `NOTICE` file

Nine bundled `.woff2` faces (Instrument Sans, Instrument Serif, JetBrains Mono) and their
three license texts are in the release set under **SIL OFL 1.1**. That is compatible with
Apache-2.0 but is **not** Apache-2.0, so the third-party attribution has to be stated rather
than implied by the root `LICENSE`. [`NOTICE`](NOTICE) carries it; it landed with the fonts
in `245d1a9`, naming each face by family, and declaring that the faces are subset.

### Also outstanding

- **No dependency manifest.** `deploy/images/router/Dockerfile` needs
  `services/router/requirements.txt`, and the private repository's version is excluded from
  publication. The reasoning stands: inventing a pin set gives a reviewer no way to tell
  which pins were measured, and installing unpinned makes two builds of one commit different
  images, so a missing file that stops the build is the honest state of that gap.

  **The figure this paragraph used to quote -- "131 dependency decisions" -- is withdrawn.**
  It was not the router's. Reported to this session on 2026-11-02, measured on the private
  tree: 131 is the sum of two `bifrost-kb` requirements files, for a service that is not in
  this release at all, and the router's own manifest is five lines, each a public PyPI range
  specifier. This repository cannot check either number -- neither tree is in it -- so the
  figure is removed rather than replaced with another one that reads as measured here. What
  it means in practice is that the blocker is small: five packages already specified in a
  file reported to contain no credential, no index directive, no VCS reference and no local
  path.

  **Both open questions here are now closed, and the file is still deliberately absent.**
  John ruled on 2026-11-02 that `services/router/` is the release's router source, and the
  import closure was run on that tree and verified in both directions -- no import lacks a
  requirement, no requirement lacks an importer, and the closure recovers the manifest
  measured by hand, which is the control that it is not measuring something else. So the
  content is settled and no longer needs deriving.

  What is left is not derivation but **placement**, which belongs to step 4: committing the
  file alone would create a half-assembled `services/router/` with no `backends/`, no
  `shared/` and no `*.py`, which measurably turns CI red rather than green -- the `images`
  job stops skipping and `docker compose build` then fails on the rest. And one decision
  remains John's: the five lines are `>=` floors, and turning them into exact pins needs a
  reading from an environment that demonstrably serves traffic, which exists only on the
  private side. RELEASE-SCOPE.md carries the closure as evidence so step 4 is a
  transcription rather than a re-derivation.
- **The four runtime JSON files** (`fleet_config.json`, `capability_registry.json`,
  `capability_profiles.json`, `bifrost_shell_policy.json`) are dispositioned as `.example`
  derivations, and **their schemas have not been derived.** `deploy/config/*.example.json`
  exist, but each one is a placeholder that records what this repository establishes about the
  file and what it does not, in `_`-prefixed prose keys; no field of any of the four schemas is
  reproduced, because this repository contains no sample, loader, test or schema for any of
  them. Of the four, only `fleet_config.json` has an established *purpose* — it carries the
  tier mapping and re-reads on mtime change. The other three are named, mounted, and otherwise
  undescribed, and `bifrost_shell_policy.json` additionally sits on one of the four open scope
  questions below. Copying the examples into `deploy/config/` will not start the router; what
  it does is give `compose.yaml`'s bind mounts real files, which matters because Docker creates
  an empty *directory* at a missing bind source.
- **`docker/.env.example` must be read line by line before it is copied.** It was classified
  into the release set on its filename alone, and a `.example` suffix is a convention rather
  than a guarantee.
- **Every file in the planned `docs/` slot is new writing.** The archive's entire `docs/`
  tree is excluded as internal, so no documentation carries over.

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
publish a router that proxies to a local model to every machine on the host's network. If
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

- **The router starts and every generation request fails.** The address is resolved per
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
     in chat, from rc8) refuse every cloud leg, and it runs no web search -- whatever it contains.
   - **An offline mode, or air-gap** (`BIFROST_AIR_GAPPED=true`, published source): **no cloud tier and no
     outbound web request, on every path.** No cascade lists a cloud tier; the image's TWO_PASS never runs
     its cloud review (rc8); and the published source makes no web search or page fetch -- the enrichment
     search, `content_fetch`, `GET`/`POST /search`, `POST /fetch` (403 `OFFLINE_NO_OUTBOUND`) and the tool
     loop's `web_search` tool are all refused (rc8), and so are the GitHub webhook's PR fetch and comment and
     the Langfuse trace export (rc9), and so is the tool loop's Home Assistant breach webhook (rc10) and the LangSmith / LangChain trace upload (rc11; see
     "Outbound clients" below). Tests assert each of these, in both trees
     (`test_offline_modes_have_no_cloud_tier`, `test_image_offline_mode_has_no_cloud_tier`,
     `test_offline_two_pass_never_reaches_a_cloud_reviewer`, `test_offline_*_no_outbound`).
     From rc12 a transport-level guard backs this in both trees (`transport_guard.py`): while an offline mode or
     air-gap is active, a connection to a host other than loopback and the configured local model and service
     hosts is refused with `OFFLINE_NO_OUTBOUND` and logged, whichever client makes it -- `httpx`, `requests`,
     `urllib`, `aiohttp`, asyncio or a raw socket (`test_rc12_transport_guard.py`,
     `test_image_offline_refuses_every_planted_client_and_online_does_not`).
   - **The durable switch is the environment, not the API.** `POST /mode` (which needs the
     `X-Bifrost-Control` token, below) changes the mode **in memory only**: a restart returns to the
     configured mode. **Set `BIFROST_AIR_GAPPED=true` in the environment** (published source) for an
     air-gap that survives a restart -- this is the recommended way to run offline. In the published
     source the Arbiter follower **never moves the router out of an offline mode**, whoever set it -- the
     configured mode, an earlier Arbiter confirm or `POST /mode` (rc9; rc8 covered only `POST /mode`). Only
     an authenticated router `POST /mode` lifts it.
   - **Control endpoints need a token.** `POST /mode`, `POST /strategy` and the chat command
     `/review on|off` change routing for every later request, so they require the header
     `X-Bifrost-Control` matching `BIFROST_CONTROL_TOKEN`: with no token configured they answer **503**
     (closed), with a wrong or missing header **401** -- in both trees (the image from rc8). With the
     token, `/review on|off` works in both trees (rc9: the published source refused it even with the
     token). The image's `/bifrost light|dual|heavy` (a profile label `/status` shows) needs the same token (rc10); in
     the published source it changes nothing. The Arbiter's mutating endpoints -- `POST /mode`, `POST`/`PATCH /board/tasks`, and the
     `/n8n/...` writes -- need the same header and the same `BIFROST_CONTROL_TOKEN` in the Arbiter's
     environment (rc9; its `POST /mode` was open, and the router followed it).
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

#### Outbound clients, and what an offline mode does with each (rc9, re-audited rc10 and rc11)

An audit of the outbound clients in both trees (`httpx`, `requests`, `urllib`, `aiohttp`, sockets, Langfuse,
webhooks) and, from rc11, of the installed SDKs that can send telemetry on its own (tracing, error reporting,
analytics). There is no SMTP or Telegram client; the one notifier is the tool loop's Home Assistant breach webhook
(rc10, below). The image (`services/router`) installs no tracing, telemetry or error-reporting SDK at all:

| client | where it goes | offline mode / air-gap |
|---|---|---|
| cloud tiers (`backends/anthropic.py`, `backends/openai_compat.py`) | a hosted provider | no cascade lists one (both trees) |
| web search (enrichment, `/search`, tool-loop `web_search`), `content_fetch`, `/fetch` | the configured SearXNG, third-party pages | refused (rc8, `offline_guard`) |
| `POST /webhook/github` -> `pr_review` diff fetch and comment | `api.github.com` | refused, 403 `OFFLINE_NO_OUTBOUND`, and the two helpers refuse too (rc9) |
| Langfuse trace export (`langfuse_client.py`) | `LANGFUSE_HOST`, only when the three `LANGFUSE_*` variables are set | not sent (rc9) |
| tool-loop breach alert (`igor_tool_loop._ha_notify_breach`) | `HA_WEBHOOK_URL`, only when it is set | not sent: the breach is logged locally only (rc10) |
| LangSmith / LangChain tracing (`langsmith`, pulled in by `langgraph`; each `router_graph`, `subtask_graph` and `autopilot_graph` run) | `api.smith.langchain.com` (or `LANGSMITH_ENDPOINT`), only when `LANGSMITH_TRACING` / `LANGCHAIN_TRACING_V2` and an API key are in the environment -- the router does not set them, but a LangChain developer's shell often does. Each run's state, prompts included, would be uploaded | not sent (rc11): `offline_guard.install_tracing_guard()` answers "tracing off" to langsmith and langchain-core, sets those variables to `false` for as long as the router is offline (and restores them after), and makes the LangSmith client drop anything it tries to send |
| `prometheus-client` (`/metrics`) | nowhere: an exporter that is scraped; it pushes nothing | nothing to stop |
| the KB service (`harness/kb`, its own container -- not the router) | ChromaDB's anonymous telemetry (PostHog) is off in code (`anonymized_telemetry=False`, and `capture` is a no-op); OpenTelemetry is installed as a ChromaDB dependency and exports nothing unless an OTel endpoint is configured; the reranker (`sentence-transformers`) downloads its model from the Hugging Face Hub the first time it loads | the router's offline mode does not reach this container. For an offline deployment, pre-load the reranker model and set `HF_HUB_OFFLINE=1` and `HF_HUB_DISABLE_TELEMETRY=1` in its environment |
| `langfuse_trace_reader.py` | `LANGFUSE_HOST` | an operator tool run by hand; it reads traces and sends no request text |
| ollama backends, the Arbiter, the KB, embeddings, the NPU classifier, n8n, warm-up, `bifrost_delegate`, `bifrost_shell`; also (rc10 audit) the Anthropic shim's call back into the router (`anthropic_adapter.py`), the Anthropic-native passthrough to an ollama host (`anthropic_passthrough.py`), the decomposer's model eviction (`autopilot_graph.py`), the subtask embeddings, AIO sandbox and KB calls (`subtask_graph.py`), RAG embeddings (`rag_inject_chromadb.py`, `embed_similarity.py`), the KB ingest pipeline (`harness/kb/pipeline.py`) and the image's routing-cache embeddings (`routing_cache_wiring.py`) | hosts you configure for your own fleet | not an egress path: these are your machines. Point them at a public host and it is one -- the offline mode does not police addresses |
| `harness/router/.github/scripts/ai_review.py` | GitHub / a model API | a CI script; it is not part of the router |
| a client not listed here (a new dependency, a raw socket) | any host | refused by the transport guard (rc12, both trees): offline, only loopback, the configured ollama / tier hosts and the router's own local services (KB, embed, Arbiter, broadcaster, MCP gateway) are reachable; `BIFROST_OFFLINE_ALLOW_HOSTS` adds hosts. The web search host is not on the list |

The GitHub webhook also **requires `GITHUB_WEBHOOK_SECRET`** (rc9): unset, it answers 503 and calls nothing (it used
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
fixed local tier), slash commands other than `/ap` and `/autopilot` (tested from rc8), and any endpoint or strategy not named above. If you rely on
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
credential leaks must all hold and be fully masked (`REVIEWER_TRUE_POSITIVES`). From rc8 a third
reviewer's corpora are fixtures too (`tests/rc8_corpora.py`): 71 ordinary snippets and 15 type annotations
must not hold, and 39 of its 40 credential leaks must hold and not be sent in the clear in each of four
contexts -- plain content, tool-call arguments as a JSON string and as an object, and a `tool_result` (the
fortieth, a `Cookie:` header, is a pinned known miss). rc9 adds the eighth reviewer's corpora
(`tests/rc9_corpora.py`: 79 ordinary snippets; 67 leaks in six contexts), and rc10 the ninth's
(`tests/rc10_corpora.py`): 74 ordinary snippets, as content and as tool-call arguments, must not hold or change;
of 42 leaks, each in nine contexts -- plain, a code fence, tool-call arguments as a string and as an object, a
tool result, a JSONL log line, an Anthropic `tool_result`, double-escaped JSON and CRLF -- 41 must hold, fail
the image's leak check and not reach a cloud payload in clear, not even ten characters of them; the
forty-second, a `Cookie:` header, is a pinned known miss. rc11 adds the tenth reviewer's
(`tests/rc11_corpora.py`): 82 ordinary snippets, as content and as tool-call arguments, must not hold or change;
of 82 leaks, each in thirteen contexts -- the nine above, a JSON object as a string, an OpenAI `tool` message, a
log line with a JSON payload, and a file cut off right after the value, with LF and with CRLF -- each leak in a
claimed format must hold, fail the image's leak check and not reach a cloud payload in clear, in each context;
the others are pinned known misses or documented exclusions. The image's own tests are
`services/router/tests/test_rc*_image_fixes.py` (rc11: `test_rc11_image_fixes.py`).

**From rc12 the tests are generated, not collected** (`test_rc12_generated_matrix.py`). Each worked example in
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

**Text inside another string (rc8).** A tool call's `arguments` is a JSON *string*; text pasted into it,
or into a log line or a JSON value, carries its line breaks as the two characters `\n` (and `\t`,
`\r`). The filter reads such text both ways: a string that holds a JSON object or array is decoded and
its contents scanned (and, in the published source, masked through the decoded structure and re-encoded),
and a literal `\n`, `\t` or `\r` counts as a line break for `KEYVALUE`, Dockerfile `ENV`, PHP `define`
and `AUTHHEADER` -- so `...\nSECRET_KEY = '...'` holds like the unescaped line. From rc10 a line may end in
LF, CRLF or a bare CR, or in an escape of any of them (`\n`, `\r`, `\r\n`), for each row that reads a line
end: an unquoted `key: value` in a Windows-saved compose file, Kubernetes Secret, nested YAML or INI file, an
HTTP header such as `X-Api-Key:`, and a tab-indented pair all hold.

| kind | catches | does not hold (documentation stand-ins, code) |
|---|---|---|
| `SECRET` | provider keys: `sk-ant-`, `sk-proj-`, `sk-svcacct-`, `sk-admin-`, `sk-None-`, legacy `sk-`, `github_pat_`, `ghp_`/`gho_`/`ghu_`/`ghs_`/`ghr_`, `glpat-`, `AIza...`, `hf_...`, `sk_live_`/`sk_test_`/`rk_live_`, `xoxb-`/`xoxp-`/..., `AKIA`/`ASIA` key ids, `sk-or-v1-`, `npm_`, Google `ya29.` access tokens; (rc8) a Slack incoming-webhook URL (`hooks.slack.com/services/...`); (rc9) SendGrid `SG.` keys; (rc10) Twilio API key SIDs (`SK` + 32 hex) | a provider prefix over a run of `x`, `X`, `*` or `0` (`sk-xxxxxxxx...`, `ghp_XXXX...`); a provider's own documentation key (AWS's example key id and secret, which end in `EXAMPLE` / `EXAMPLEKEY`; anything containing `EXAMPLE`) |
| `KEYVALUE` | an assignment (`=`, `:` or `=>`) to a key that ENDS in a credential word, with a literal value of two characters or more: `password`, `DB_PASSWORD`, `DB_PASS`, `MYSQL_PWD`, `POSTGRES_PASSWORD:`, `passphrase`, `client_secret`, `GITHUB_TOKEN`, `OPENAI_API_KEY`, `AWS_SECRET_ACCESS_KEY`, `"api-key": "..."`; camelCase keys (`clientSecret`, `accessToken`, `dbPassword`, `apiToken`, `openaiApiKey`); glued keys (`PGPASSWORD`, `apikey`); PHP/Ruby `'password' => '...'`; a long command-line flag with its value (`--password X`, `--token=X`, `--api-key "X"`); a JSON pair escaped inside another string (`{\"password\": \"...\"}`). Short values count: `password=admin`, `MYSQL_ROOT_PASSWORD=pw`, `password=1234`. Also (rc7): a pair inside a nested YAML map (docker-compose `environment:`, a Kubernetes Secret's `stringData:`/`data:`, list-form `- POSTGRES_PASSWORD=...`); a JSON object pair anywhere in a request -- tool-call arguments as an object, an Anthropic `tool_use` input or `tool_result`, a tool schema's `default`/`example`/`examples`/`const` under a credential-named property; Go `:=`; prefixed string literals (`b'...'`, `r"..."`, `f"..."` without a substitution, `@"..."`) and a method called on a literal (`"...".encode()`); a URL query parameter (`?api_key=...`, `&token=...`); a key starting with `_` (`.npmrc` `_authToken=`); a quoted `curl -H 'X-API-Key: ...'`; Dockerfile `ENV KEY value`; `curl -u user:pass`; a `.netrc` `password` after a `machine` line; Docker `config.json` `"auth"` (a base64 blob); XML `<password>...</password>`; PHP `define('DB_PASSWORD', '...')`; SQL `IDENTIFIED BY '...'` / `WITH PASSWORD '...'`; (rc8) an AWS secret behind its console label (`Secret access key: ...`); (rc9) the role forms `CREATE`/`ALTER ROLE`/`USER ... [WITH] [LOGIN] [ENCRYPTED] PASSWORD '...'` (also inside `psql -c "..."`) and MySQL `SET PASSWORD [FOR ...] = '...'`; (rc10) each row above with CRLF, CR or escaped line ends; an
unquoted value with punctuation inside it (`DB_PASSWORD=Xy7;Qz9...`, also `, ) ] } ' "` and a backtick), held and
masked whole -- trailing punctuation still ends a value (`password: hunter2},`); Azure `AccountKey=` /
`SharedAccessKey=`; an XML value on its own line between the tags; a NUMBER in an object pair (`{"password": 84729163}`, at the same length floor as text); (rc11) a quoted value with an escaped quote inside it (`DB_PASSWORD="Zq\"Lk8..."`), a value cut off before its closing quote or tag -- a truncated file read (`SECRET_KEY = 'Qyk4...`, `<password>...`, `define('DB_PASSWORD', '...`, `PASSWORD '...`), six characters or more -- a prefixed literal written inside escaped JSON (`@\"...\"`, `r\"...\"`), and JSON encoded twice | a value containing `EXAMPLE` (AWS's documented example keys -- the same exclusion as the `SECRET` row, applied to assignments too: `password = "...EXAMPLE..."` does not hold); (rc11) a variable as the value in an argument list or after a quoted key in a dict literal (`f(token=tok)`, `def f(token=None)`, `{'password': pw}`) and a generic call or type (`writable<string | null>(null)`); `max_tokens=4096`, `max_token=4096`, `token_type: bearer`, `password_policy: ...`, `secret_name: ...`, `bypass=1`, prose (`password: my dog` -- with `:` and no quotes the value must be the whole rest of the line), form and schema words (`Password: required`, `secrets: inherit`), a short number for a non-password word (`token=42`), masked (`********`), placeholders (`password=password`, `changeme`, `your_password_here`), templates (`${X}`, `${ X }`, `${{ secrets.X }}`, `{{x}}`, `<your-token>`), references and code (`os.environ[...]`, `cfg.secret`, `useToken()`, `env::var(...)`, `API_KEY`, `password == x`, a member access such as `response.token` or `import.meta.env.X`, `await getToken()`, `new Token()`, a shell substitution `$(...)` or backticks (also inside double quotes), a placeholder behind a provider prefix (`sk-xxxxxxxx`), a concatenation `'Bearer ' + t`), SQL placeholders (`$1`, `:token`, `@token`), `${VAR:0:4}`, `pwd: /var/www`; short flags (`-p`); stand-ins (`REPLACE_ME`, `CHANGEME`, `YOUR_API_KEY_HERE`, `insert-your-key-here`); an f-string with a substitution (`f"Bearer {t}"`); `auth:` set to anything but a base64 blob (`auth: true`, `auth: basic`); (rc8) a type annotation after `:` -- a primitive type word or a CamelCase type name (`password: SecretStr`, `private_key: bytes`, `apiKey: ApiKey;`, `access_token: AccessToken`, `token: jwt`); (rc9) a constant named after itself (`SET_TOKEN = 'SET_TOKEN'`, `'auth/SET_TOKEN'`), `PASSWORD NULL`, `password_encryption = '...'` |
| `AUTHHEADER`, `BEARER` | `Authorization: Basic|Bearer|Token ...`, a bare `Bearer <token>`; (rc8) the header written as code or JSON: `{"Authorization": "Basic ..."}`, `{'Authorization': 'Token ...'}`, `headers["Authorization"] = "..."`, `req.Header.Set("Authorization", "...")`, a JS object, a JSON pair whose key is `authorization` or `proxy-authorization`, and `Proxy-Authorization:`; (rc9) the whole token, base64 `+`, `/` and `=` included, and a JSON-escaped `\/`; (rc10) a percent-encoded
byte (`%2F`) and an inner `:` | code that builds the header (`f'Token {t}'`, `'Bearer ' + t`, `"Bearer "+tok`), a template (`Bearer ${TOKEN}`), a placeholder (`Basic <base64>`), prose (`bearer token/credential`) |
| `PEM` | private key blocks: RSA, EC, OPENSSH, PKCS#8, encrypted, PGP; (rc8) a base64-encoded private key block (kubeconfig `client-key-data`, a Kubernetes `tls.key`); (rc9) a key with NO END line (a truncated file read, `head id_rsa`): the BEGIN line and each key-body line after it -- base64, a PEM header, blank -- joined by real or escaped (`\n`) line breaks | a base64 certificate (`certificate-authority-data`) -- it is public |
| `DBURL` | a password in the user-info part of a connection URL (postgres, mysql, redis, ...); (rc10) a password
that contains `@`, masked to the last `@` before the host | a `${DB_PASSWORD}`-style template in that position |
| `JWT`, `HEXSECRET` | a JSON Web Token; a hex run of 32+ characters with a credential word in the 64 characters before it, on the same line (`api key`, `key`, `token`, `secret`, `password`, `auth`, `bearer`, `signature`, `hmac`, `private key`) | a hex run with no credential word before it: `sha256sum` output, `Digest: ...`, an image id, a git SHA, an MD5, a UUID without dashes, a request id; a digest-labelled value (`sha256:`, `md5`, `checksum=`) |
| `PRIVIP`, `CGNAT`, `PRIVIP6` | RFC 1918, link-local `169.254/16`, CGNAT `100.64/10`, IPv6 unique-local with a host part -- also inside a tag (`<host>ADDR</host>`), in angle brackets (`<ADDR>`), after a shell redirect (`>ADDR`) or an underscore (`host_ADDR`) | a four-part version pinned with `==`/`>=`/`~=`, bounded by `<` or `>` against a package name (`pkg<ADDR`, where ADDR is a four-part number), or written with a leading `v`; a bare IPv6 prefix with no host part |
| `INTERNALHOST` | hosts on private DNS suffixes: `*.internal`, `*.local`, `*.lan`, `*.corp`, `*.intranet`, `*.home.arpa` -- including in a URL, as an `ssh`/`curl` target and in prose, with any first label (`app` or `config` followed by a private suffix) | code: the suffix word used as a call or in an attribute chain (Python's thread-local helper, an object attribute), and a dotted name starting with a common code name (`self`, `app`, `config`, `ctx`, ...) when it is assigned, called, subscripted, or is the right-hand side of an assignment or a call argument |
| `WINPATH`, `NIXPATH`, `UNCPATH` | `C:\Users\<name>\...` (either slash, any case, and with doubled backslashes as pasted from JSON or a Python string), `/home/<name>`, `/Users/<name>`, `\\host\share` (also doubled) | placeholder users: `user`, `username`, `you`, `me`, `Public`, `Shared`; the default account of a CI runner or a stock cloud image (`runner`, `ubuntu`, `ec2-user`, `vagrant`, `circleci`, `travis`) |
| `EMAIL` | an e-mail address | reserved example domains (`example.com`/`.org`/`.net`, `.example`, `.test`, `.invalid`, `.localhost`), `@users.noreply.github.com`, `git@host` / `hg@host` -- an SSH remote, not a person (`git@host:org/repo.git`, and from rc11 `ssh git@github.com`), the user part of a URL (`ssh://git@host/org/repo`) |
| `TERM` | any word in `BIFROST_PRIVACY_TERMS` | |
| `SCAN_ERROR` | a message the scanner cannot read, or nested deeper than it reads -- held unconditionally: also with the
leak check off, for an exempt source and with the filter off (the image from rc10) | |

**JSON escapes** (rc9): text that carries JSON string escapes but is not one JSON value -- a JSONL log, a log
line with a prefix -- is also read through them (`\/` -> `/`, `\u0026` -> `&`, `\u003d` -> `=`, ...), so
`pgsql:\/\/user:pw@...` and `?q=1\u0026api_key=...` are read as written; the mask maps what it finds back onto the
escaped text. From rc11 the view decodes each string escape (`\"`, `\'`, `\\`, `\n`, `\r`, `\t`, `\/` and
`\uXXXX`) and is taken again over its own result, up to three levels, so a prefixed literal written inside JSON
(`@\"...\"`, `r\"...\"`) and JSON encoded twice (a JSON string holding JSON text) are read as written.
From rc12 the hold, the mask and the leak check read one canonical set of views of each string
(`egress_shapes.canonical_views`, the same module in both trees): the text as written, its line endings
normalised (CRLF and a bare CR read as LF), and each escape level decoded (up to three), each with a map back to
the original characters. A shape found in any view is masked in the original.

**The mask is best-effort, and it fails closed (rc11).** Like the filter, the mask recognises the shapes in the
table below and nothing else. Within that, one rule does not depend on finding the exact end of a value: when a
credential's value is quoted, escaped (`"...\"..."`), carries a string prefix (`@"..."`, `r"..."`), is cut off
before its closing quote or tag, or was found only through an unescaped view of the text (escaped or
double-escaped JSON), the mask replaces everything from the start of the value to the end of its logical line --
the next CR, LF, or escaped `\r` / `\n`. From rc12 the rule is the same for an unquoted value, and only a CLEANLY
quoted one stops early: one quote character at each end, no quote, backslash or line break inside, and nothing
after the closing quote but spaces and the end of the line, `,`, `;`, `)`, `]`, `}` or a comment. That value is
masked to its closing quote (`password = "..."  # rotate yearly` keeps the comment); anything else goes to the
end of the line, with the same extent under LF, CRLF, a bare CR and their escapes. The rest of that line is lost to the cloud model; the credential is not
sent. And the leak check refuses a payload in which value text is still glued to a placeholder -- eight or more
value characters directly after it, or after one quote, the sign that a mask stopped inside a value -- as it
refuses a key body after a PEM placeholder or base64 after a BEARER placeholder (rc9), a KEYVALUE placeholder
followed by punctuation and more value characters, a DBURL placeholder followed by a second `...@` before the
host, and a BEARER placeholder followed by `:` or `%` (rc10). A provider token cut off by a truncation -- the text
ends inside it, or the next line is a `[... truncated ...]` marker -- is held and masked from its prefix when what
is left reads as key material (a digit, or both cases; `AKIA` / `ASIA` and Twilio `SK` by their charset), and an
element cut off inside its closing tag (`<password>...</pa`) is read as unterminated (rc11). The generated matrix
found three more cut-off shapes, held and masked from rc12 at a cut (the text ends, or a truncation line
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
a Docker `"auth"` value that is not base64; (rc8) an unquoted password after `:` that is itself a CamelCase
pair of words (`password: CorrectHorse`), which reads as a type annotation; a credential split across two
content parts; and `.netrc`
lines with no `machine` line before them (pinned by `test_rc7_known_misses`); (rc9) a credential in a CSV or
markdown-table column, a YAML anchor value (`password: &pw ...`), `redis-cli -a <password>` and an htpasswd
bcrypt line (pinned by `test_known_miss_pinned` and `test_rc9_unclaimed_rows_pinned`); (rc11) Terraform's
`variable "db_password" { default = "..." }` (the key is `default`), `gh secret set NAME --body "..."` and an
unquoted value with a space in it after `:` (`password: two words` reads as prose) (pinned by
`test_rc11_known_misses_pinned`); (rc12) a JWT cut off inside its payload -- two segments and no signature is
what the JWT row excludes (pinned in `KNOWN_CELL_MISSES` of `test_rc12_generated_matrix.py`). Put such values in
`BIFROST_PRIVACY_TERMS` if they matter to you. **Known false positives**: an address on a domain
the filter cannot tell from a real one (`foo@bar.baz`), a four-part version written without an
operator or a `v`, container or cluster addresses (Docker's and Kubernetes' default ranges), which
are private addresses, and a pagination cursor named like a token (`nextPageToken: "CAoQAA"`).

The published source also MASKS the credential kinds (`SECRET`, `KEYVALUE` values, `AUTHHEADER`,
`BEARER`, `PEM`, `DBURL` passwords, `JWT`, `HEXSECRET`) in each request it does send to a cloud
tier -- the same definitions the hold uses (`egress_shapes.py`), in each string the hold reads:
content of any shape, nested tool results, tool-call arguments as a string or an object, message
`name`, and the tool definitions, and (rc7) JSON object pairs, whose value is replaced and key kept.
Each shape is decided against the original text before anything is replaced. The mask reads the same
shapes as the hold, carries a quoted, escaped or truncated value to the end of its line (rc11, above), and the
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
| `BIFROST_EGRESS_LEAK_ENFORCE` | `0` turns the leak check's refusal into a log line -- except for a payload the router cannot read (`SCAN_ERROR`), which is held either way (rc10) | `1` (refuse) |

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
or `"thinking": False` (always off) to its `TIER_BACKENDS` entry in `config.py`. A request
that sends a think value goes to ollama's native `/api/chat`, because the OpenAI-compatible
endpoint ignores the field. Tiers without the key behave exactly as before v1.1, unless the caller
sends an explicit `"thinking": false`.

On that native path only: if a reasoning model spends its whole reply on thinking and then
stops, that text is returned as the answer, the same way with and without streaming, and never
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

### Upgrading from an untagged `main` checkout (pre-1.1)

v1.1.0 is the first tagged release; there is no tagged 1.0. If you deployed an earlier checkout of
`main` -- "v1.0" in these notes -- read this first. Four behaviours change with no new
configuration:

1. **COMPLEX requests now go to Claude, a paid tier, in three modes.** In the image's
   `WORKSHOP` (the default), `CLOUD_PLUS` and `CLOUD_ONLY` modes the COMPLEX cascade was
   `3-gemini` (Gemini 2.5 Flash). `3-gemini` is retired, and the cascade is now `3-claude`
   (`claude-sonnet-4-5`), the tier FRONTIER already used; the TWO_PASS reviewer for COMPLEX
   follows it. Claude is billed per token at a higher rate than Gemini Flash.
   - **A deployment with only a Gemini key** (no `ANTHROPIC_API_KEY`) now fails every COMPLEX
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
   the review hit `max_tokens`) instead of always `stop`.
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
- The four runtime JSON files in `deploy/config/` (see below). The `.example.json` files exist;
  their **schemas** do not, so copying them is not yet enough to run.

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
`up`. There is no default because every plausible default is wrong: inside a container,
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
what `deploy/README.md` step 1 has always told you to do, and as of this change it is also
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
the interpolation environment each one resolved to the **empty string** and overrode whatever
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
`bifrost_shell_policy.json`. Each is read by the application as
`Path(__file__).parent / "<name>.json"`, so `compose.yaml` mounts them one file at a time to
exact paths rather than mounting a directory -- a directory mounted onto `/app` would shadow
the application code. They are mounted read-only, so the container cannot drift from what you
edited, and `fleet_config.json` re-reads on mtime change on every request, so editing it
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
emits CRLF whatever shell runs it, so the content comes out right and the bytes wrong -- and
the test that compares file to generator then fails for a reason with no visible cause.

### How the no-egress profile differs

It is an overlay, applied on top of `compose.yaml`, and it changes exactly one thing: the
`rameau` network becomes `internal: true`. That removes the network's gateway, so containers
on it have no route off the host -- no internet, no LAN, no DNS beyond Docker's embedded
resolver -- enforced by the network stack rather than by anything the application promises.

It is an overlay rather than a Compose `profiles:` key because `profiles:` selects which
*services* run and cannot change a network's properties. Expressing it as a profile would
mean a second copy of every service on a second network, and two definitions of one service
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
**every delegated leaf**, fail-closed, while `/health` still answers 200. A healthcheck on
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

Rows marked 2026-11-02 were measured on Docker 29.4.2 / Compose v5.1.3; the build row is from
the CI runner at `30ba18d` on `main`, docker 28.0.4.

| step | state |
|---|---|
| `python -m pytest` (the whole suite) | **works.** 2,156 passed, 5 skipped, 1 xfailed, 0 failures, 0 errors. |
| `python -m pytest shared/test_resolver.py` | **works.** 87 passed when last measured alone. |
| `python shared/resolver.py --write-examples` | **works.** Regenerates both example env files, and CI regenerates-and-diffs to keep that true. |
| `docker compose -f deploy/compose.yaml config` | **works.** Parses and resolves all three services, with `RAMEAU_OLLAMA_URL` set. |
| `docker compose -f deploy/compose.yaml -f deploy/compose.no-egress.yaml config` | **works.** Parses and resolves. |
| the same, with `RAMEAU_OLLAMA_URL` unset | **fails, correctly.** `required variable RAMEAU_OLLAMA_URL is missing a value`. This is the designed behavior and CI asserts it. |
| `docker compose build` | **works.** All three images build on the runner. |
| `docker compose up` | **blocked, on configuration rather than code.** The router needs the four runtime JSON files and this repository has not derived their schemas; `shell-mcp` needs a bearer token you generate. |
| copying the four runtime JSON files | **works, and does not get you a running router.** `deploy/config/*.example.json` exist as placeholders; their schemas have not been derived. |

Until step 4 landed, `build` and `up` both failed before reaching any instruction in any
Dockerfile -- `unable to prepare context: path "...\services\router" not found`, which arrived
before anything was downloaded. That is no longer reachable, and it is worth knowing it was
never a misconfiguration to debug: it was step 4 of the assembly order not having happened.
What remains between a green build and a running stack is the runtime config, which is a
smaller and much better-defined gap.

All three images now build from this tree, on the CI runner at `30ba18d`. Before step 4 the
Dockerfiles had only been exercised against a throwaway stub context, created and then
discarded; the digest-pinned base images resolved when that was done on 2026-11-02. Nothing
from that stub is in this repository -- `services/` holds the assembled source and nothing
else, which was the point of keeping it absent rather than ignored until the day it appeared.

## Provenance, stated plainly

RAMEAU is the public, feature-limited release of a routing layer that runs on a private
multi-host setup. The private deployment is not published and its history is not this
repository's history: this tree is assembled from an allowlisted, credential-scrubbed
subset, and its git history begins at that assembled state.

Anything this README claims about behavior is either in the code in this repository or it
is removed from this README. Measured figures carry the configuration they were measured on,
or they are not quoted.

## Contributing

Not open for contributions yet. [SECURITY.md](SECURITY.md) describes how to
report a vulnerability, which is in scope now.
