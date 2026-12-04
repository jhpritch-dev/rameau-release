# Release scope (the v0.1 assembly scope)

This document was written as the scope for "v0.1", the name the source landed under. No v0.1 was
tagged: the first tag is **v1.1.0**, which ships this scope plus the changes in
[RELEASE-NOTES-v1.1.md](RELEASE-NOTES-v1.1.md). "v0.1" below names the scope, not a release.

This document exists so that the README never has to claim something the code does not do.
It is the contract: anything cut is listed here as cut, by name.

## Assembly order, and why it is this order

This repository was created as scaffolding first and received source second. That is
deliberate, not an accident of scheduling. Steps 1-4 are done and step 5 is substantially
done; each is marked below rather than described in a status line that would drift from it.

1. **Scaffolding** — license, ignore rules, secret-scanning CI, this document. *Done.*
2. **Allowlist** — an explicit, mechanically generated list of which paths from the private
   archive enter this tree. A release built by excluding what looks internal will miss
   something; a release built by including only what is approved will not.
3. **Scrub** — credential removal, verified by more than one independent scanner over both
   the working tree and the full history of the source archive.
4. **Source lands** — assembled from the allowlist, into a history that begins here. *Done
   2026-11-13, in `245d1a9` and the four commits that made it green.* Three contexts:
   `services/router/` (29 files), `services/portal/` (28), `services/shell-mcp/` (2).
5. **Containerization** — the Compose stack and an offline profile. *The stack is here and
   all three images build on the runner. The offline profile
   (`deploy/compose.no-egress.yaml`) is written and CI validates that it overlays
   `compose.yaml` and still resolves — which is parsing, not running. Nothing has yet
   brought the stack up under it, so "the egress restrictions hold" is unproven and is not
   claimed here.*
6. **Hardening and release** — documentation, an independent final scan, then the tag. *Not
   started.*

Step 4 does not begin until step 3 reads clean. The ordering is the whole point: a
credential committed to a private repository has still left the machine it was on, and no
later rewrite un-sends it.

## In scope for v0.1

| area | included |
|---|---|
| OpenAI-compatible endpoint | chat completions, streaming and non-streaming |
| request classification | the pre-generation classifier and its tier bands |
| tier selection and cascade | fallthrough when a tier is unavailable |
| request cache | the near-duplicate cache in front of the classifier -- **in the image since 2026-11-13, shipped OFF**; see the ruling below |
| configuration | a single documented config surface plus `.env.example` |
| deployment | Docker Compose, including a profile that runs with no egress |
| observability | structured logs and basic request metrics |
| egress hold | the privacy filter that keeps a request carrying private material off cloud tiers, plus the `X-Bifrost-Egress: local` directive -- **added in v1.1 at the maintainer's direction, 2026-12-01**; README "Keeping private requests local" |
| the portal | the existing web UI, as it stands -- **ruled in by John 2026-10-27** |
| autopilot | the planning graph and its orchestration -- **ruled in by John 2026-10-27** |
| the shell-MCP server | the delegated-shell MCP service and its compose wiring -- **ruled in by John 2026-11-03** |
| delegated tool execution | the decomposer, `bifrost_delegate` and `igor_tool_loop` -- **ruled in by John 2026-11-03** |

The last four rows were added by ruling, not by drafting, and the reason is recorded
below under "A scope gap and a scope contradiction, both settled by ruling" -- the
census had already selected both families and this table did not name them.

### THIS TABLE IS SATISFIED AT THE REPOSITORY LEVEL, NOT AT THE IMAGE LEVEL — measured 2026-11-13

Recorded because the distinction is invisible from the table and a reader will not guess it.
Four of the rows above name code that **is in this repository and is not in the router
image**:

| row | where it actually lives |
|---|---|
| request cache | `harness/router/routing_cache.py`, `routing_cache_serve_path.py`, `embed_similarity.py` |
| autopilot | `harness/router/autopilot_graph.py`, `autopilot_state.py` |
| delegated tool execution | `harness/router/bifrost_delegate.py`, `igor_tool_loop.py`, `decomposer_prompt.py` |
| the shell-MCP server | its own image and service since 2026-11-13 — this row IS wired |

The measurement: `harness/router/` holds **55** top-level modules; `services/router/`, which
is the build context the image is `COPY`'d from, holds **8** — `arbiter`, `classifier`,
`commands`, `config`, `main`, `metrics`, `review_prompts`, `strategies`. The shipped
`main.py` imports none of the modules above; its local imports are `classifier`, `config`,
`strategies`, `review_prompts`, `commands` and the three backends. So `docker compose up`
gets a router that classifies, selects a tier and cascades, and does **not** cache, plan or
delegate.

The open question was whether the default IMAGE is meant to be the reduced router it was, or
whether `services/router/` was short of modules the allowlist selected. It was a scope
question, not a defect, and it needed the same kind of ruling the last four rows got.

#### RULED 2026-11-13 by John: the cache goes IN the image, the autopilot stays OUT

Asked as that question and answered in those terms — "include the cache system, leave
autopilot out". What changed in the tree:

| row | image state after this ruling |
|---|---|
| request cache | **IN.** `routing_cache.py` and `routing_cache_serve_path.py` are in `services/router/`, byte-identical to the published source and pinned there by a test. Wired through `routing_cache_wiring.py`, `numpy` pinned in the image manifest, `shared/resolver.py` added to the build context so the embedding endpoint resolves through the registry |
| autopilot | **OUT of the image, still published as source.** `autopilot_graph.py` and `autopilot_state.py` stay under `harness/router/` only |
| delegated tool execution | unchanged — still repository-level only; this ruling did not reach it |

**THIS REVERSES PART OF THE 2026-10-27 RULING, and the reversal is the point of saying so.**
The in-scope table above carries "autopilot | the planning graph and its orchestration —
**ruled in by John 2026-10-27**", and the cut table's overnight row was narrowed on the same
day specifically to protect it. Both of those stand as written: the autopilot remains in v0.1
in the sense this document has always used — it is in this tree and it is published. What
2026-11-13 settles is the narrower question those rows never addressed, which is what the
default container runs. Autopilot: not that.

So the two rulings are consistent only because "in v0.1" and "in the image" are different
claims, which is the distinction this whole section exists to draw. Do not collapse them when
quoting either one.

**The cache ships OFF.** `routing_cache.serve_enabled()` is false for an unset
`BIFROST_ROUTING_CACHE_SERVE`, and with it unset no cache is constructed and no persisted
file is read, so the shipped default behaviour is identical to the router before this ruling.
Including a feature and enabling it are also different claims; this ruling is the first.

`embed_similarity.py` is NOT part of this. It is the separate advisory second-signal feature
tied to the cut NPU path, it is not the cache's vector source, and it carries a
masked-address literal fallback of exactly the kind the resolver exists to prevent. It stays
under `harness/router/` with the autopilot.

What would be a defect is a reader inferring from the table that the container runs
everything in it, so the table now says where to look instead.

## Explicitly NOT in v0.1

Listed, not forgotten. Each is either host-specific, depends on infrastructure that is not
being published, or is large enough to deserve its own release.

| cut | reason |
|---|---|
| overnight orchestration / scheduled self-improvement | operationally entangled with a specific fleet. **Narrowed 2026-10-27:** this cuts the scheduled overnight RUNNER and its fleet wiring, NOT the autopilot planning graph, which is ruled in above |
| the agent sandbox | depends on a Linux-only isolation mechanism not present on every host. **Narrowed 2026-11-04:** this cuts the sandbox ISOLATION layer, not the shell-MCP server, which is ruled in above |
| NPU classification path | hardware-specific, and the measured failure rate on the one host that has it is too high to publish |
| the router's bundled skill registry | **Cut by John 2026-11-13.** Sixteen Markdown files under `services/router/skills/`, read by nothing in the image — `services/router/*.py` contains no reference to `skills/` at all, so they were inert payload. They carried named machines and their LAN addresses in two mutually-de-masking styles, a Tailscale funnel, a k3d control plane, a session codename, and a cascade reference that contradicted `config.py` in eight places. Preflight B2 asserted the directory was present; **B8 now asserts it is absent, and that no `COPY` names it** |
| `deploy/compose/` (6 files) | **Cut by John 2026-11-13**, and it was never dispositioned by this document at all — it appears nowhere above or below, which is how it survived step 4. Nothing in the repository referenced any of it: every CI and README reference is to `deploy/compose.yaml`, the release's own file at `deploy/`. `docker-compose.build.yml` defined 10 services whose every build context was `../src/bifrost-*`, paths that do not exist here, and 6 of those services are cut from v0.1 by rows above. It also carried build-host absolute paths — `verify-context.py` loaded `dirtycheck.py` from a staging directory by absolute path, with the staging date in it — which the router Dockerfile names as one of three things that *had* to change for the release |
| quantum-related experiments | research, not product |
| workflow-automation integration | third-party service wiring, host-specific |
| messaging bridges and notification transports | credential-bearing by nature |
| the portal **redesign** | its own track, with its own design review. **Clarified 2026-10-27:** this only ever cut the redesign; the existing portal is ruled in above |
| GitOps / continuous-deploy layer | a ship-path concern, not a routing concern |
| multi-host fleet management | the private deployment's shape is not the product |
| benchmark harness and published throughput figures | figures belong to hardware; publishing them would invite machine-to-machine comparison, which this project explicitly does not do |

If a week of the release schedule slips, the slack is taken from the bottom of the in-scope
table — never from the scrub or the scanning steps.

### A directory this document never dispositioned — `deploy/compose/`, cut 2026-11-13

Recorded separately because the *reason it survived* is the finding, not its contents.

Every other item in this release was dispositioned: ruled in, ruled out, or named as an
obligation. `deploy/compose/` was none of those. It appears nowhere in this document, so
no gate asked about it, no obligation covered it, and step 4 copied it in with everything
else. **Absence from a scope document is not a disposition, and nothing here could tell
the difference** — which is the generalisable part: the census and the preflight both
check that declared things are correct, and neither can see something nobody declared.

What it held, measured 2026-11-13:

| file | what it was |
|---|---|
| `docker-compose.build.yml` | 590 lines, 10 services, every build context `../src/bifrost-*` |
| `verify-context.py` | a throwaway probe loading `dirtycheck.py` from a build-host absolute path |
| `docker-compose.bifrost-shell-mcp.yml` | superseded by the `shell-mcp` service in `deploy/compose.yaml` |
| `bifrost-shell-mcp-server.yaml` | a private image tag, `bifrost-shell-mcp:v1` |
| `bifrost-mcp-catalog-bootstrap.yaml` | an MCP catalog bootstrap for a private registry |
| `observability/prometheus-config.yaml` | scrape config for services not in v0.1 |

No guard replaces it, deliberately, and the contrast with B8 is the reason. The skill
registry needed one because a `COPY` could put it back in an image; nothing references
this directory, so its return would be inert and a guard would assert a path that was
never load-bearing. What this cut argues for instead is that **a new top-level directory
under `deploy/` should be dispositioned here before it lands**, which is a review habit
and not something a gate can check.

**A related defect, fixed in the same change.** `checks.py` — which ships inside the
shell-mcp image — carried `Machine: <name> (<drive-letter build path>)` in its module
docstring. Edited in the published file under `harness/router/` and re-copied, because
the pair is byte-identity-pinned by a test and patching the service copy alone would have
left the published source still carrying it. After this change no file in any `services/`
build context names a machine or a build-host path.

**NOT fixed, and left as a scope question:** 23 build-host absolute paths remain across
about a dozen files under `harness/`, which is published source rather than image
payload. `tools/scan_private_literals.py` has no rule for the shape, so none of them is
gated. Adding one would turn CI red in 23 places at once and needs a ruling on whether a
build-host path is a disclosure this release cares about outside an image — the router
Dockerfile says it is, for itself, and 23 survivors suggest it was never applied as a
blanket rule.

## Known assembly obligations, recorded before they can be forgotten

From the allowlist census of 2026-10-27, after the operator rulings of that date:
**282 of 7,009 source paths selected, 3,757,558 bytes.** Transforms: 200 straight
copies, 68 needing the resolver sweep, 7 derived as `.example`, 7 needing documentation
scrubbing. Twenty paths remain undecided and are triaged separately.

Earlier figures circulated for this census — 286/3.4 MB, and later 294/4.0 MB with 207
sweep files — are both superseded. The first predates a re-run; the second predates the
rulings that removed twelve paths and corrected 130 transforms.

### A scope gap and a scope contradiction, both settled by ruling (2026-10-27)

**37% of the selected set was scope this document did not grant.** Measured against
`allowlist.json`: 53 unique RELEASE paths, 1,392,077 of 3,757,558 bytes, in families the
tables above either cut or never mentioned.

| family | RELEASE paths | bytes | what the tables said |
|---|---|---|---|
| portal | 35 | 872,218 | **nothing** — the in-scope table named no UI at all |
| autopilot | 6 | 332,580 | cut, as "overnight orchestration / scheduled self-improvement" |
| `igor_tool_loop.py` | 1 | 110,359 | nothing |
| `bifrost_delegate.py` | 1 | 37,616 | nothing |
| decomposer | 4 | 29,503 | nothing |
| shell-mcp | 6 | 9,801 | cut, as "the agent sandbox" |

**Every byte figure in this document is a GIT BLOB size, not a filesystem size, and it is
measured on the ARCHIVED CAPTURE at the census commit — not on live upstream code.** Three
things follow, and a figure whose basis is unstated is the defect all three guard against.

*The basis is the stored object.* It is what `git cat-file -s` reports, which is the only
basis on which the whole set adds up consistently: verified across the selection at 302 of
302 rows. A `stat` over a checked-out worktree disagrees wherever checkout line endings
differ from the stored form — on 231 of those 302 files — because a CRLF checkout of an LF
blob is larger than the blob. Four of the six families above are affected: `stat` makes
autopilot 11,726 bytes larger, `igor_tool_loop.py` 2,089, `bifrost_delegate.py` 780,
decomposer 719 and shell-mcp 65. The portal's 872,218 is identical on both bases, so that
one figure can be re-measured either way.

*The commit is the one recorded in `allowlist.json`*, and the basis has not drifted since:
every one of the 302 selected paths has the same blob at the archive's current tip as at the
census commit, so no figure above is stale relative to the tree it describes.

*But the capture is not upstream.* These are sizes of the archived copy that will be
published, not of the code still being developed. `igor_tool_loop.py` is the clearest case:
**110,359 bytes here, while the live upstream file has since grown past 120 KB** under
later work. The number above is correct for what ships; what the divergence raises is a
separate question — whether the capture should be refreshed before release — and it must not
be "corrected" by substituting an upstream size, which would mix two bases in one column.

These were two different defects and it matters which was which. For **autopilot** the cut
list named the family and the census selected it anyway: a contradiction, where two parts
of one document disagreed and a reader could cite either. For the **portal** there was
nothing to contradict — the in-scope table lists seven areas and none of them is a user
interface, so 872 KB of UI was being assembled under a scope that never addressed it. A
gap is the worse of the two, because a contradiction announces itself and a gap does not.

**John ruled on 2026-10-27: portal and autopilot stay in.** Both now have in-scope rows,
the two cut rows are narrowed to say what they actually cut, and the compose service list
can be written against this table.

**John ruled on the remaining four on 2026-11-03, and all six families are now settled.**
`igor_tool_loop.py`, `bifrost_delegate.py` and the decomposer were selected and named by
neither table — the same gap as the portal. They are now in scope under one row,
*delegated tool execution*. `docker/shell-mcp/` was the sharper case: the cut list named
"the agent sandbox" directly while six shell-mcp paths were selected, a live contradiction
between two parts of this document. It resolves in favor of the selection — the shell-MCP
server has its own in-scope row, and the cut row is narrowed to the isolation layer it
actually cuts.

So the table above is a record of how the scope was repaired, not a list of open
questions. Each of the six families now appears in the in-scope table, and the two cut
rows that used to contradict it say what they cut.

- **A `NOTICE` file is required at the root.** Nine `.woff2` faces (Instrument Sans,
  Instrument Serif, JetBrains Mono) and their three OFL license texts are in the release
  set. SIL OFL 1.1 is compatible with Apache-2.0 but is *not* Apache-2.0, so the third-party
  attribution has to be stated rather than implied. **DISCHARGED in `245d1a9`**: the fonts
  landed and `NOTICE` landed with them, as this note said it should. The step-4 preflight's
  A4 now asserts the coupling rather than trusting it — `NOTICE` must exist the moment any
  font is tracked — and its arm was re-anchored in `f12f524`, because once `NOTICE` existed
  the old mutation was testing the case A4 is supposed to accept.
- **`docker/.env.example` must be read line by line before it is copied.** It was classified
  into the release set on its *filename* alone. A `.example` suffix is a convention, not a
  guarantee, and this is exactly the kind of file where the convention is most often broken.
- **`shared/resolver.py` — DISCHARGED** in `3a59271`, with its defects fixed in the
  commit that carries this note. It exists, it is covered by tests, and it resolves every
  endpoint from the environment with no fallback to a literal address.

  What it was actually needed for turned out not to be what this note assumed. The
  archive's addresses had already been redacted *in place*, which left fourteen `getenv`
  call sites across eight files defaulting to values like `http://192.168.x.4:11436` —
  not a leak, and not a working value either. The resolver's job is to refuse those
  loudly rather than fail as a DNS lookup several layers below the real mistake.

- **The two example env files are generated, and are deliberately two files.**
  `.env.example` carries loopback values for running on a host;
  `deploy/profiles/compose.env.example` addresses services by name for running inside a
  container network. One file could not serve both: inside a container, loopback is the
  container itself, so a host-oriented file silently points every endpoint at nothing.
  CI regenerates both and diffs them, so "generated from the registry" is a gate rather
  than a claim.

- **200 of the 282 selected paths are a safe byte copy.** 68 need the resolver sweep, 7
  must be derived as `.example` files, and 7 need documentation scrubbing. The assembly
  is still a transform rather than a copy, but it is a third of the size this note first
  recorded: the sweep had been assigned by file *extension*, and **130 of the 207 files
  it named were found to carry no private literal and were reclassified as straight
  copies**, with a further 9 leaving the release set entirely. It is now decided by
  reading the file.

  An earlier draft of this line said 145. That figure came from an exploratory scan
  using five host-and-path patterns, while the census that decides the transform uses
  seven — it also counts a redacted octet and a private IP. The eight-file gap is
  exactly that class: files such as `fetch_guard.py` and `vite.config.js` carry
  `192.168.x.N` placeholders and none of the host patterns, and the census is right to
  keep them in the sweep, because a redacted placeholder is a non-working value. 130 is
  the number this sentence describes and the only one a reader can reconstruct from
  `allowlist.json`; 145 answered a different question.
- **Every file in the planned `docs/` slot is new writing.** The source archive's entire
  `docs/` tree is excluded as internal, so no documentation carries over.
- **`bfg-1.14.0.jar` (GPLv3, 13.8 MB, two copies) is excluded** and must be named in the
  wipe ledger. A GPL artefact reaching an Apache-2.0 release would be a license conflict,
  not merely unwanted weight.

No model weights exist anywhere in the source archive, so none can leak into the release.

### Containerization findings of 2026-11-02, recorded before step 5 begins

Both Dockerfiles were exercised against a throwaway stub build context, created outside git
and discarded; no stub reached this repository and `services/` was still absent at the time
rather than ignored. (It is present now — step 4 landed 2026-11-13 — so this section is a
record of what was found before the real contexts existed, and is left in the past tense it
was written in rather than back-dated.) Four defects were found and discharged. Two obligations remain, and they
remain because this repository cannot settle them, which is why they are written here
rather than left in commit messages.

- **The pre-push credential gate was not running — DISCHARGED in `28f7c82`.** It was stored
  mode `100644`, so git skipped it and pushed anyway, reporting that as a `hint:` beside a
  *successful* push. `README.md` and the hook's own header describe it as fail-closed and
  as the only layer that blocks a credential before the object reaches the remote. It had
  never run once.

  **This generalizes into an obligation on step 4.** This tree is assembled on Windows,
  which does not carry the executable bit, and `.gitattributes` normalizes line endings
  only — `* text=auto eol=lf` has nothing to say about file modes. So every file arriving
  at step 4 whose job depends on being executable will arrive `100644` and will fail
  *silently*. Assert the mode after assembly, and do not infer it from the file working
  when invoked by hand: `bash <file>` works regardless.

- **Both `.dockerignore` files were read by nothing — DISCHARGED in `97727b8`.** They sat
  in `deploy/images/<svc>/` while the build contexts are `services/<svc>/`, and Docker
  reads an ignore-file only from the context root or as `<dockerfile-name>.dockerignore`
  beside the Dockerfile. Every pattern in both was inert, which left `COPY *.py ./` bounded
  by nothing and the router list's "never, under any circumstances" block — `.env`,
  `*.pem`, `*.key`, `.netrc`, `.git-credentials` — not in force at all.

- **`profiles/compose.env` did not reach the router — DISCHARGED in `c4e3620`.** The five
  optional endpoints were re-declared under `environment:`, which outranks `env_file:`, so
  each resolved to the empty string and overrode the operator's file; the resolver treats
  empty as unset, so they were reported as not configured. CI now writes a sentinel into
  that file and requires it to survive into the router's resolved environment.

- **`npm ci` can exit 0 having installed nothing — GUARDED in `fdf4008`.** A fatal failure
  in the pinned node image printed `npm error Exit handler never called!` and returned
  success, after which the build ran three more instructions and died at
  `sh: vite: not found`.

### Containerization findings of 2026-11-03

Found and discharged in this repository, with Docker 29.4.2 / Compose v5.1.3 available, so
the compose claims below are measured rather than parsed by eye. Two further items are left
open at the end, and they are open because taking them would be deciding something rather
than fixing something.

- **Both `.dockerignore` "never, under any circumstances" blocks were root-anchored and
  could not reach the directories the same files re-admit wholesale — DISCHARGED.** This is
  the second defect in these two files and it is sharper than the first. The filename fix of
  `97727b8` made them *read*; it did not make the credential block *cover* anything.

  Docker matches an ignore pattern against the whole context-relative path and a single `*`
  does not cross a `/`, so `*.pem` matches `foo.pem` and not `backends/foo.pem`. Both files
  re-admit directories wholesale — `backends/**` and `skills/**` on the router, `src/**` and
  `public/**` on the portal — which is precisely where the block was needed and the one place
  it did not apply. Each file's own comment says the block exists so that "a future edit
  which re-admits a directory cannot sweep one of these in as a side effect"; the
  re-admissions were already there.

  Measured in throwaway stub contexts built outside git and discarded, not reasoned about.
  With the previous patterns, `backends/inner.pem`, `backends/inner.key`, `skills/inner.pem`,
  `public/leaked.pem`, `public/leaked.key` and `src/leaked.key` all arrived in the built
  image, while `root.pem` and `root.key` were correctly excluded. The portal also admitted
  `src/BifrostPortal_fixed.jsx` and `src/BifrostPortal_v2.jsx`, which defeats its two
  stale-copy patterns outright — an editor's `_fixed` copy lives next to the original, in
  `src/`, which is the only place those patterns were ever meant to guard.

  **On the portal this reaches further than the image.** Vite copies `public/` verbatim into
  `dist/`, and the serve stage does `COPY --from=build /app/dist/ /usr/share/nginx/html/`, so
  a key under `public/` would not merely enter the context — nginx would serve it.

  Both blocks are now recursive (`**/`), which was measured to subsume the root-anchored
  form, so no twin is kept beside it. The router's `**/__pycache__/` and `**/*.pyc` lines were
  already in that form, which is the evidence the rule was known and simply not applied to the
  credential shapes. After the change the same probes exclude all eight planted files while
  `main.py`, `bifrost_delegate.py`, `requirements.txt`, `backends/mod.py`, `skills/guide.md`,
  `index.html`, `nginx.conf`, `package.json`, `vite.config.js`, `src/main.jsx`,
  `src/BifrostPortal.jsx`, `public/logo.svg` and `public/assets/font.woff2` still arrive.

  **One pattern block was deliberately NOT made recursive**, and the font above is why. The
  portal's stale-build-output block (`assets/`, `index-*.js`, `index-*.css`, `dist/`) guards a
  build output committed at the app root. Recursive, `assets/` would also exclude
  `public/assets/` — an ordinary place for static files, and this release set carries nine
  `.woff2` faces. That would silently drop legitimate content to guard a file never seen
  anywhere but the root.

- **Nothing enforced the filename coupling the fix of `97727b8` depends on — DISCHARGED.**
  Both files warn in prose that `git mv`-ing either one alone disarms the other silently. CI
  now asserts it, driven from `docker compose config` rather than from a glob, so it follows
  the Dockerfile compose actually names: for every service with a `build:` stanza the
  `<dockerfile-name>.dockerignore` beside it must exist, be tracked, and begin with a bare
  `**`. Verified both ways — it passes on the tree as it stands, and renaming
  `deploy/images/portal/Dockerfile.dockerignore` back to `.dockerignore` makes it fail with
  the reason named.

- **The `env_file` control asserted two of the three router URLs it claimed — DISCHARGED.**
  The step's comment said three and its loop listed `RAMEAU_ROUTER_URL` and
  `RAMEAU_ROUTER_HEALTH_URL`, so removing `RAMEAU_ROUTER_CHAT_URL` from `compose.yaml`'s
  `environment:` would have let the operator's file reach it with the step still green.
  `shared/test_resolver.py` checks all three against the file's text, so the property was
  covered elsewhere; the control was not. Verified with a `compose.env` setting a sentinel
  chat URL: compose.yaml wins for all three.

- **Five citations named a file that no longer exists — DISCHARGED.** All four
  `deploy/config/*.example.json` cited `deploy/images/router/.dockerignore`, the name that was
  disarmed and renamed on 2026-11-02, and `fleet_config.example.json` additionally cited a
  line number in it. It is now cited by block rather than by line, because a line number in a
  citation rots. The same file carried two `_not_established` entries that contradicted each
  other — a superseded one left beside its replacement — and the superseded one is removed.

- **`deploy/README.md` said the build "fails on that COPY", and today it stops earlier —
  CORRECTED.** With neither context assembled the build never reaches an instruction in either
  Dockerfile: `docker compose -f compose.yaml build` returns `unable to prepare context: path
  ".../services/portal" not found`. The COPY failure is the *next* one, reached once step 4
  lands the source with the manifest still absent. Both statements are now in the file, in
  that order.

- **`BIFROST_HOST` could not be set from `profiles/compose.env`, and nothing said so —
  CORRECTED in documentation only.** It is declared under the portal's `environment:`, which
  outranks `env_file:`; measured with the file setting it, the portal still resolved the
  default. This is not the router's defect repeated: the variable needs a working default,
  because `${VAR:-}` would blank the one name the envsubst filter exists for. The behavior is
  right and was undocumented, so `deploy/README.md` and `compose.yaml` now name the shell and
  `deploy/.env` as its home.

#### Verified unchanged, so that a later reader need not re-measure

- `.env.example` and `deploy/profiles/compose.env.example` are **byte-identical** to what
  `shared/resolver.py` generates. The header comment claiming they are generated is true, and
  CI's regenerate-and-diff step is what keeps it true.
- The no-egress overlay changes **exactly one key** and nothing else. Diffed resolved against
  resolved: `networks.rameau.internal: true` is added, `driver: bridge` survives the merge, and
  the services are identical between base and overlay. (Two services when this was measured,
  three since 2026-11-13. The overlay needed no edit for the third, and that is a property of
  where it acts rather than luck: it restricts the NETWORK, so every service on `rameau` is
  covered by construction. A per-service overlay would have silently left `shell-mcp` with
  egress.)
- `shared/test_resolver.py`: 87 passed.

#### OPEN after 2026-11-03, and deliberately not taken here

- **The six addressed-but-undefined services, re-confirmed and still open.** Measured again
  from `docker compose config` rather than from the file text: the registry's `COMPOSE_SERVICE`
  targets seven service names, the stack defines `router` and `portal`, and `arbiter`,
  `broadcaster`, `embed`, `kb`, `ollama` and `search` are addressed and undefined.

  The obvious fix — have `describe("compose")` emit those six commented out, so a file copied
  unedited is safe by default — is **not taken, because the repository has pinned the opposite
  contract**. `test_both_profiles_define_EXACTLY_the_same_keys` asserts that the loopback and
  compose profiles define the same keys, so commenting six out in one of them requires editing
  that test. A test is where this repository records a decision, and changing one to permit a
  change is how a decision gets taken quietly. It needs the owner of the deploy surface, not a
  reviewer.

  Stated so the decision is a choice between two named things: **(a)** keep both profiles
  key-identical and keep the blanking instruction load-bearing in `deploy/README.md`, which is
  today's state; **(b)** emit the six as commented-out lines with their derived values intact,
  which makes an unedited copy safe and preserves the reference value, at the cost of the
  key-identity property and the test that holds it.

- **Both services share one `env_file:` anchor, so each receives the other's variables.**
  Measured: with `profiles/compose.env` setting a `BIFROST_*` name, that name reaches the
  *router*; the portal receives the `RAMEAU_*` endpoints. The count depends on the file and
  is therefore quoted with its condition: **9** when `compose.env.example` is copied
  verbatim, which is the case an operator meets because `deploy/README.md` step 1 says
  to copy it, and **5** when only the five non-router endpoints are set. Neither is read — nginx
  substitutes only `^BIFROST_` and the router resolves only `RAMEAU_*` — so nothing misbehaves.
  Splitting the anchor is a deploy-surface change with a real
  argument on each side (a future `BIFROST_*` the portal *should* read from the file would need
  the anchor to stay), so it is recorded rather than taken.

  **This entry said "all six" and "no documented claim is false", and both were wrong
  in the same sentence: the second was falsified by the first. CORRECTED 2026-11-03.**
  Six is not reachable in either case. The figure came from a throwaway test file that
  set the five optional endpoints plus `RAMEAU_ROUTER_CHAT_URL`, and was then
  generalized as a property of the shipped example rather than read off it. **That is
  the same defect as the withdrawn "131 dependency decisions"** and the one
  `PROVENANCE` in `shared/resolver.py` exists to prevent: a number lifted from the
  wrong instrument and quoted without the configuration it was measured on. Found by
  the independent review of 2026-11-03, not by the session that wrote it, which is an
  argument for the review rather than a footnote to it.

- **The step-5 acceptance test still cannot be run here**, for the reason already recorded: the
  one delegated-leaf invocation is owed by the private side, and the four runtime JSON files are
  placeholders with no schema. `docker compose build` was run and stops at context preparation,
  as above. Nothing in this session's changes moves that.

#### SETTLED: the release derives from the LIVE `nginx.conf`, and the symptom table is exact

`nginx.conf` is **not in this repository** — a sweep for `nginx*.conf` and
`*.conf.template` finds nothing, and it arrives with the unassembled `services/portal/`
context. Four statements here were therefore predicting the behavior of a file this
repository does not contain, and four of them were wrong about the symptom. The shapes
below were reported by the session assembling the release, with no values; the nginx
behavior they are read against was reproduced here against the pinned `nginx:alpine`.

Eight live `proxy_pass` directives. Three more are commented out, which is why a bare
`grep -c proxy_pass` returns eleven and misleads.

| form | count | resolved |
|---|---|---|
| `proxy_pass http://host.docker.internal:<port>;` — literal | 5 | at config load |
| `set $up_X http://${ENVVAR}:<port>;` then `proxy_pass $up_X;` | 3 | at request time, via the single `resolver` |

Swept for any other literal host: there is none. So only the three deferred routes can 502
while the SPA keeps serving, and an unresolvable literal is fatal when nginx parses its
config. **The verdict does not depend on the 5/3 split** — one unresolvable literal is
enough to fail config load, so "the portal does not start at all" holds even if someone
disputes the counts. Note that `deploy/compose.yaml`'s own comment independently names five
`host.docker.internal` routes, which agrees.

**Which variant: the live one.** The private tree holds two and they are not byte-identical.
The live file carries one `resolver` directive and three `set $` directives; the
`.CORRECTED` candidate, which sits in a `_defect-fixes/` directory, carries neither and
**was never applied**. So the release derives from the live variant and this table does not
flip. A divergent unapplied variant exists and would change it if adopted — adopting it is a
decision separate from the release, and is not taken here.

**Scope of the failure mode, so no one reads it as the shipped stack being broken.**
`deploy/compose.yaml` passes `extra_hosts: host.docker.internal:host-gateway`, so inside
this stack the name resolves and none of this bites. It applies to the portal image run
*outside* the stack without the equivalent `--add-host`.

#### SETTLED: `fleet_config.json` is a second address surface BY INTENT — fold nothing

Answered 2026-11-02 by the assembling session, as shapes with no values: the file carries
endpoint addresses. Each entry of a top-level `tiers` list has a `base_url`, a full
`scheme://host:port` with an explicit port; nine in the private router's copy, ten in an
older backup. The file has three top-level keys.

**This is deliberate, and the registry structurally cannot do this file's job.** The router
`stat`s the file and reloads it when its mtime changes. Environment variables are fixed at
process start, so an environment-resolved registry cannot re-tier a running router — and
re-tiering without a restart is the entire point of the mtime re-read. The boundary:

- `shared/resolver.py`'s registry owns **endpoints fixed at deploy time**.
- `fleet_config.json` owns **backends re-tiered at run time**.

Two surfaces, two lifetimes, both intended. So the registry's guarantee is **bounded, not
defective**, and no text in this repository should imply it ought to have absorbed the other
— the earlier "and nowhere else" wording did imply that, and was corrected rather than
softened. Nothing is to be folded.

**One detail that bounds what a test may assert.** The same key has carried two host forms:
named hosts in the router's copy, dotted quads in an older backup. An assertion that the
file holds only service names would be true of one copy and false of the other. The shape
that holds for both is `^https?://[^/]+:\d+$`.

#### OPEN: the generated compose example addresses six services the stack does not define

Verified in this repository, not reported: `shared/resolver.py`'s `COMPOSE_SERVICE` maps its
nine endpoints onto seven service names, and `deploy/compose.yaml` defines two. Six are
addressed and undefined — `arbiter`, `broadcaster`, `embed`, `kb`, `ollama`, `search`.

```
resolver COMPOSE_SERVICE targets: arbiter broadcaster embed kb ollama router search
compose.yaml defines:             portal router
addressed but NOT defined:        arbiter broadcaster embed kb ollama search  (6 of 7)
```

`compose.yaml` explains at length why those services are absent — none of their images is
part of v0.1 — and the generated example is correct for a deployment that *does* run them.
But an operator who copies it unedited into this stack gets six names the container network
cannot resolve. **This belongs to whatever generates
`deploy/profiles/compose.env.example` from the registry, not to the deploy documentation**,
which is why it is recorded here rather than papered over with a note. Still open.

**Re-confirmed 2026-11-03, and the two candidate remedies are now named** -- see
"OPEN after 2026-11-03" above, which also records why neither was taken there: the
repository pins the current contract in a test, and editing a test to permit a change
is how a decision gets taken quietly.

#### Three decisions left deliberately untaken, recorded so nobody takes them quietly

- **The `BIFROST_HOST` rename.** It changes the deploy surface of a public repository.
- **The `HEARTH_VEGA8_URL` alias** in `shared/resolver.py`. Not the same class as the above:
  an alias *accepts* an old name, whereas a compose variable *asks an operator to set* one.
  The registry already keeps it only as a compatibility alias and says why.
- **The pre-rewrite SHA residue.**

#### RULED 2026-11-02 BY JOHN: `services/router/` is the release's router source

The two candidates and their measured differences are kept below, because the ruling is only
legible against them, and because a later reader should be able to see that it was a decision
rather than an inference.

| | `services/router/` | `bifrost-router/` |
|---|---|---|
| `.py` files | 12 | 11 |
| subdirectories | `backends/` | `backends/`, `skills/` |
| carries `requirements.txt` | yes | no |
| distinct third-party imports | 5 | 9 |

**This settles the manifest's contents. It does not settle the assembly.** `skills/` exists
only under the other tree, and `COPY skills/ /app/skills/` needs it present or the build
fails on it. So step 4 draws from both trees, and assembling `services/router/` is still not
a copy of one directory. That obligation stands unchanged below.

#### DISCHARGED: the import closure, run on the ruled tree and verified in both directions

Run on the private side on 2026-11-02, because the closure needs the tree this repository
cannot see. Nothing here can check it; it is recorded so that step 4 is a transcription
rather than a re-derivation.

The decisive result is that **the shipping set turns out to be the whole tree**, so the
closure is a remap that happens to coincide with a copy — which is worth stating precisely,
because it means no third-party import is reachable only from excluded code:

```
ignore file   ** deny-all, then re-admit requirements.txt, *.py, backends/, backends/**,
              skills/, skills/** -- then re-deny .env*, keys, tests/, test_*.py,
              *_test.py, __pycache__, *.pyc and the rest
COPY groups   requirements.txt | backends/ | skills/ | *.py  (TOP LEVEL ONLY)

shipping set  8 top-level .py + 4 under backends/ = 12 files. No .py exists in that
              tree outside those two groups, and none of the 12 matches test_*.py
              or *_test.py.

closure       28 top-level imports -> 16 stdlib, 7 local, 5 third-party
              uncovered imports: 0        unused requirements: 0
```

**Positive control holds:** the closure recovers all five lines of the manifest measured by
hand. A closure that cannot reproduce that is measuring something else, which is the only
reason to trust the zeros above.

So the manifest is complete and minimal **for the file set the release actually ships**, not
merely for the tree it came from. That distinction was the whole point of requiring a remap.

The five package names are still not transcribed here. The earlier reason — that a scope
document invites someone to copy them and skip the verification — has expired now that the
verification is done, but the better one remains: release source does not belong in a scope
document, and the first place those lines should appear is a `requirements.txt` that survived
this closure. They are parked durably on the private side with this measurement beside them.

#### DECISION NOT TAKEN HERE: the file is not placed yet, and the reason is measured

Placing `services/router/requirements.txt` now would leave that directory holding a manifest
and none of the source it describes — no `backends/`, no `skills/`, no `*.py`. That is not
merely untidy. It measurably **turns CI red**:

```
neither context present (today)      -> present=false, images job skips, green
a lone requirements.txt in services/router/
                                     -> present=true, "HALF-ASSEMBLED TREE",
                                        docker compose build runs and fails
```

The `images` job's half-assembled-tree branch exists for exactly this and fires correctly, so
the half-step is caught rather than silently shipped. Selecting a file for the release is an
assembly decision in any case; this one waits for step 4, with the closure above standing in
for the work so nothing is lost by waiting.

#### STILL JOHN'S: floors or exact pins

The five lines are `>=` floors. Floors are honest about what was tested and leave the image
unreproducible; pins are reproducible but assert that a specific version works, which is only
true if measured. A pin would have to be read from an environment that demonstrably serves
traffic — a `pip freeze` filtered to those distributions and their transitive closure, with
each pin's source recorded. No such environment is reachable from the release side, so absent
one, **keep the floors** rather than invent pins.

#### TWO NAME TRAPS FOR WHOEVER WRITES THE FILE

- The metrics client's **import name uses an underscore and its distribution a hyphen**. pip
  normalizes the two, so a line written either way installs, but the mapping is to be read
  from `importlib.metadata.packages_distributions()` in an environment where the packages are
  installed — never from recall. This is the same class as `yaml` → `PyYAML`.
- **`uvicorn[standard]` is not `uvicorn`.** Dropping the extras marker silently removes the
  parts that server needs in order to serve, and the Dockerfile's `CMD` already depends on
  them. Named here because `uvicorn` is already public in this repository; the other three
  packages are not named for the reason above.

#### HOW IT MUST BE VERIFIED, because a green build proves almost nothing here

A successful `docker build` proves the `COPY` groups resolve. A missing requirement fails at
**import time inside the container, after a green build**. So:

- start the container and **exercise one delegated leaf**. `/status` returning 200 is
  explicitly insufficient, for the `bifrost_delegate.py` reason recorded above — it is read
  off disk with `ast`, imported by nothing, and its absence makes the tool loop refuse every
  delegated leaf while `/status` still answers 200.
- keep `--no-cache-dir`, as the Dockerfile already does, so a stale wheel cache cannot make a
  broken manifest look installable.

#### OBLIGATION (VOID 2026-11-13): `skills/` and the manifest live in DIFFERENT private trees

> **This obligation is discharged by removal, not by being met.** John ruled the skill
> registry cut; there is no `skills/` to locate, the Dockerfile's `COPY skills/` layer
> is gone, and the ignore file no longer re-admits the directory. Preflight B2 is
> retired and **B8 asserts the absence from both ends** — no directory, and no `COPY`
> naming one — because a cut only holds if something notices it coming back.
>
> The reasoning below is kept because it was correct about the artefact it was written
> for, and because its central warning now reads as the opposite instruction: do not
> create an empty `skills/` to get past a `COPY` that no longer exists.


`COPY skills/ /app/skills/` needs that directory present in the context or the build fails
on it, exactly as it currently fails on `requirements.txt`. Reported: `skills/` exists only
under `bifrost-router/`, holds nine files, all Markdown, zero `.py` — so it contributes no
third-party import and cannot change the manifest.

The consequence is the point: **the directory the Dockerfile needs and the manifest it needs
were measured in different trees**, so assembling `services/router/` is not a copy of one
directory. Whoever runs step 4 has to know that before starting.

**Do not create an empty `skills/` to get past the `COPY`.** It would make the build go green
while shipping a router with no skills — the same failure shape as every other item in this
section.

#### A withdrawn figure, recorded because it was load-bearing

Three places in this repository — `README.md`, `deploy/README.md` and
`deploy/images/router/Dockerfile` — justified the missing manifest with "131 dependency
decisions made by guesswork". That figure was another service's: reported as the sum of two
`bifrost-kb` requirements files, for a service not in this release. The router's own manifest
is five lines.

It is withdrawn in all three rather than replaced, because this repository can check neither
number. The reasoning it carried is sound and never depended on the size, which is why the
reasoning stays. But the figure was the stated reason the build is *allowed* to stop, and a
measurement read off another instrument's output is precisely what `PROVENANCE` in
`shared/resolver.py` exists to prevent — the `search` endpoint's port was wrong the same way.

#### The compose wiring has now been exercised once, against a stub

Recorded because until 2026-11-02 it had never run at all, and because `deploy/compose.yaml`
names it as the part most likely to be wrong at step 5: each service's build context is
`../services/<name>` while its `dockerfile` is `../../deploy/images/<name>/Dockerfile` — a
Dockerfile outside its own context, resolved relative to the context. `docker build`
exercises none of that, and the `images` CI job that would is skipped until step 4. So the
one path nobody had run was the one identified as likeliest to break.

Run through `docker compose -f deploy/compose.yaml build` against a throwaway stub context
created outside git and discarded. Three results, all of them what the stack intends:

- **The wiring resolves.** Both build definitions loaded and both contexts transferred in one
  invocation — 446 B for the router and 61 kB for the portal, which also shows the ignore
  files bounding the contexts rather than uploading the trees.
- **`RAMEAU_COMMIT` reaches the image through compose's own `${RAMEAU_COMMIT:-unknown}`
  declaration**, not via `--build-arg`, which would have bypassed the declaration and tested
  nothing. Set, it arrives as both the `ENV` and the
  `org.opencontainers.image.revision` label; unset, the label reads `unknown`, so the default
  in the declaration is what applies.
- **The required-variable control holds for `build`, not only for `config`.** With
  `RAMEAU_OLLAMA_URL` absent, `docker compose build` refuses during interpolation with the
  registry's own message. This had only ever been asserted for `config`; `build` is now
  known to be covered by the same refusal.

What this does NOT establish: anything about the assembled source. A stub proves the wiring
and the instruction order; the manifest is still decided by the acceptance test in
deploy/README.md, because a missing requirement fails at import time after a green build.

One environment caveat, so the result is not read as stronger than it is: the container in
which this was run intercepts TLS, so the dependency-install layers needed a CA shim added to
a scratch copy of each Dockerfile. The wiring and the required-variable results were obtained
*without* it — they fail or succeed before any package is fetched. Only the completed builds
and the `RAMEAU_COMMIT` result required it.

#### DECIDED by delegation 2026-11-02: do NOT adopt the `.CORRECTED` `nginx.conf` variant

John delegated this. The decision rests on the counts already settled above, not on the
filename, and it does not require seeing the file.

| | live variant | `.CORRECTED` |
|---|---|---|
| literal upstreams, resolved at config load | 5 | **8** |
| variable upstreams behind one `resolver`, resolved per request | 3 | **0** |

The two forms fail in opposite directions, and that is the whole decision. A literal
upstream is resolved when nginx **parses** its config: one name that does not resolve and
the container exits or crash-loops, taking the whole site down, `/` included. A variable
upstream behind a `resolver` is resolved **per request**: that route 502s while the SPA keeps
serving.

So adopting `.CORRECTED` would convert three request-time routes into config-load routes —
it moves three failures from *degrade* to *does not start*.

**That is the wrong direction for this release specifically**, and the reason is already
settled in this document: v0.1 defines three services -- `router`, `portal` and `shell-mcp`,
the third added 2026-11-13 -- and ships no image for `arbiter`, `kb`, `broadcaster` or
`search`. A portal whose upstreams are all resolved at config load is a
portal that must have every backend present to start at all. Under the live variant the same
absence costs those panels and leaves the site up.

**Not established here, and the decision does not depend on it:** which routes the three
variable upstreams serve. `nginx.conf` is not in this repository. What is established is the
*direction* — three routes move from request-time to config-load — and that is sufficient,
because no assignment of routes makes "cannot start" preferable to "one panel is empty" for
a release that deliberately omits backends.

The candidate is not deleted and nothing is rewritten: it stays unapplied on the private
side. If v0.1 ever defines all of its referenced backends, this decision should be re-taken,
because the argument above expires at that point.

#### DECIDED by delegation 2026-11-02: define none of the six, and remove none of them

Also delegated. Two decisions, because "referenced but undefined" has two possible answers
and the brief was right that defining is not the default.

**Define none.** Per service, with the reason already in `deploy/compose.yaml` rather than
invented here:

| service | why it is not defined |
|---|---|
| `ollama` | inference stays on the host; a container wanting the accelerator needs device passthrough, which ties the stack to one vendor's driver stack. A host-boundary input by design. |
| `embed` | the same boundary: kept separate so embeddings never contend with generation on one accelerator, and `PROVENANCE` records that the private deployment runs it natively rather than in a container. |
| `arbiter`, `kb`, `broadcaster`, `search` | none of their images is part of v0.1, so defining them would describe a stack this repository cannot build. |

Defining any of them would produce a service that comes up and serves nothing — a green
surface over an unrun thing, which is the same defect class as a `?` finding count and as an
empty `skills/`. None is defined.

**Remove none of the references, and this one is a DECLINE with its cost stated.** The
references are not in `compose.yaml`; they are in the compose-form env example generated from
`COMPOSE_SERVICE`. Blanking the six there would be safe-by-construction rather than
safe-by-instruction, which is the better kind — but it was measured against what it costs:

- `test_the_published_ports_do_not_come_back_in_the_compose_example` is a **named regression
  guard**, carrying the exact wrong values that shipped on 2026-10-27 — `:8091`, `:8092`,
  `:11436` among them. Those belong to `kb`, `broadcaster` and `embed`. Blank those lines and
  the guard can no longer fail for the three endpoints it was written to protect. **A guard
  that cannot fire is the defect this repository has spent the most effort removing**, and
  trading one away for a convenience is not a trade this document should record as an
  improvement.
- The generated file serves both cases by design. `compose.yaml` says those endpoints "are
  URLs if you have them and blank if you do not", so `http://kb:8090` is correct guidance for
  an operator who *does* run one on the network, and deleting it serves the operator who does
  not at the expense of the one who does.
- The risk it would remove is already addressed by instruction: `828b6c2` made the generated
  header say, in capitals, that blanking every endpoint you do not run is required rather
  than optional, and it names the six.

What is NOT a reason to decline, recorded so the weak argument is not mistaken for a strong
one: `test_the_compose_example_addresses_the_listen_port` would also stop covering those six,
and that one does not matter — it is circular by construction for exactly these endpoints,
as `PROVENANCE` says of itself, because both sides of the comparison derive from the
registry.

**The obligation this leaves.** The residual risk is an operator who does not read the
header. If step 4 or step 5 shows one actually tripping on it, the fix is to blank the six in
the generator *and* re-anchor that regression guard to something non-circular in the same
change — not to blank them and let the guard go quiet. Named here so the second half cannot
be forgotten.

#### SUSPENDED: the delegated-leaf criterion — that capability is not in the ruled tree

Reported 2026-11-02 by the session that can read the private tree, measured against the
source John ruled into scope on that date, `services/router/`. Nothing here is checkable
from inside this repository; the counts are counts.

```
bifrost_delegate.py in the ruled tree   : NO
igor_tool_loop.py   in the ruled tree   : NO
files mentioning delegate / tool_loop   : 0 / 0
files mentioning subtask / tool_calls   : 0 / 0
files mentioning tools= / "tools"       : 0 / 0
function_call                           : 0
POSITIVE CONTROL -- FastAPI              : 2 files
```

**The positive control is what makes those zeros mean anything.** The same sweep over the
same tree finds FastAPI in two files, so the instrument works and the zeros are absences
rather than a broken search. The ruled router registers 16 routes and no tool or
function-calling surface, with no `add_api_route`, `APIRouter` or `include_router`, so there
is no second registration path hiding one.

So **there is no delegated leaf to exercise.** The delegate exists in the live private
checkout and a July snapshot; it is in neither candidate tree of the release's own source
snapshot.

**What this breaks here.** Measured in this repository: six files instruct a reader to
exercise a delegated leaf, or explain the acceptance criterion in terms of it —
`README.md`, `deploy/README.md`, `deploy/compose.yaml`,
`deploy/images/router/Dockerfile`, `deploy/images/router/Dockerfile.dockerignore`, and this
document. Each is now an instruction that cannot be carried out. **An unsatisfiable
instruction is worse than an open question**, because a reader at step 5 will assume they
have misread it, so each one is marked suspended and points here. The *reasoning* is kept
rather than deleted: it is sound, and it is true of a different artefact.

This is a claim that was true when written and was invalidated by a later ruling, in
documents with no way to notice — the same class as a gate certifying a stale claim.

**And the insufficiency runs the other way now.** The criterion existed because a 200 was
said to prove nothing. Reported module-scope measurement of the ruled tree:

```
main.py module-scope local imports      : classifier, backends (all three),
                                          strategies, commands, metrics
main.py LAZY local imports of those     : 0
lazy imports of the five requirements,
  across the whole ruled tree           : exactly ONE -- `import uvicorn`, inside a
                                          function that cannot run without it
```

Four of the five requirements resolve before the app can answer anything, and the fifth
cannot be absent from a process that is serving. **For the ruled scope, if the container
answers any request at all, every requirement resolved** — so a 200 *is* sufficient for the
manifest question, and the stated reason it is not names a file the artefact does not
contain.

#### The replacement, STAGED AND NOT ADOPTED

If the ruling is that v0.1 ships no delegation, acceptance becomes three legs with distinct
failure modes. Recorded so the work is not re-derived; **not adopted, because the ruling has
not been made.**

1. **The manifest.** Start the container; any 200 discharges all five requirements, for the
   reason measured above. Keep `--no-cache-dir`, as the Dockerfile does.
2. **A real backend call.** `httpx` is imported at startup and never exercised by it, so a
   wrong endpoint URL, a TLS interception or a wrong tier name fails only on a real request.
   `POST /v1/chat/completions` with a trivial prompt, asserting a **non-empty completion**
   rather than a 200 — this router has a measured 200-with-empty-content mode when a
   thinking model's output lands in a side channel, so "200" and "answered" are different
   claims. That distinction is already in `README.md` as a design property; here it is the
   difference between a test and a formality.
3. **The runtime config files.** The four runtime JSON files are read at run time rather than
   imported, which is exactly why CI cannot host this. `GET /classify` exercises the
   classifier against that config and `GET /cascade/{band}` the tier table; a missing or
   unparseable config is invisible to legs 1 and 2.

Leg 1 **replaces** the delegated-leaf test. Legs 2 and 3 are what a 200 genuinely does not
prove, and neither was in the original criterion — so the replacement is not a weakening.

The three routes named in legs 2 and 3 are proposed by the measuring session; this
repository cannot confirm they are among the 16.

#### The ruling this waits on, with the options as reported

It is the `bifrost_delegate.py` scope question, already open above. What is new is that it
now blocks a deliverable and makes live documents wrong rather than leaving a question open.

| option | consequence |
|---|---|
| accept the ruled scope, restate acceptance as the three legs | smallest; the delegate is simply not in v0.1 |
| extend the ruling to include the delegate and tool loop | **this row was wrong and is corrected below (2026-11-03).** It said "entangled sibling tree, four more packages, eight module names it imports without containing"; that came from a stale snapshot. Re-measured: the closure is **self-contained**, the manifest delta is **two** packages, and nothing is imported-but-absent |
| test against the live router | tests the private system, so it cannot discharge the release's acceptance at all |

The measuring session recommends the first, and so do I, for a reason this document already
holds: the release's acceptance must be discharged by the release's artefact. The third
option fails that on its face, and the second reopens a closure that was verified in both
directions. **Recorded; none adopted.**

#### A second claim the same measurement strands: `/livez`

`livez` and `readyz` both count 0 in the ruled tree, yet this repository asserts in several
places that the application serves `/livez` for liveness. Measured here, it appears in:
`shared/resolver.py`'s `router_health` comment, the failure message of
`test_the_health_probe_target_is_not_the_unfalsifiable_route`, `README.md`, and
`deploy/README.md`'s acceptance procedure, which curls it.

The test does not break — it asserts the probe target is `/health`, which is correct and
unaffected — but its message repeats the claim, so the inventory is recorded here rather
than churned now. The primary claims are marked; the correct remedy depends on the same
ruling, because a tree that gains the delegate may gain `/livez` with it.

#### KNOWN AND NOT RULED: two private-range strings remain reachable in this history

`b465f4a` rebased two redaction-mask test fixtures off the private /24 and onto TEST-NET-1.
The tip is clean and a sweep confirms it. The residue behind it is larger than one commit,
and it is in **two different kinds of object**, which is the part that matters for anyone
costing a remedy. Measured on `main` at `d28dc87`, counts only:

| object | surface |
|---|---|
| the tip's tree | 0 |
| trees | **20 of 30 commits**, `eb31a16` (where it entered) through `f31be0c` |
| commit **messages** | **2 commits, 4 lines** — `b465f4a` (3) and `9c96ab1` (1) |

**A rewrite scoped to blobs would leave the messages untouched and would read as
complete.** That is the trap: the tree surface is the one a filter finds, and the message
surface is the one that then survives, so a remedy has two kinds of object to reach rather
than one.

`b465f4a` is the commit that removed the strings, and its message quotes them because it
explained the rebase by showing before-and-after pairs — which necessarily republished the
private form in the course of recording its removal. `9c96ab1` predates that work and was
not previously counted.

Recorded as a decision rather than a non-issue, with the reasoning on both sides, because
each side is true:

- **It grants little.** The range is RFC 1918, non-routable and in use on a very large number
  of networks, so knowing it identifies nothing and reaches nothing.
- **It violates this repository's own stated rule**, the first of the rules below: no address
  from the private deployment appears here. A rule that is suspended once it becomes
  inconvenient is not a rule, and the whole release is organized around that one.

And unlike a credential, **an address cannot be rotated** — the remedy that this document
prescribes for a leaked secret has no analogue. The rule immediately below also says a
rewrite does not un-send what has already left the machine it was on, which cuts against
rewriting history to fix it: the rewrite would change what a future clone sees without
changing what has already been distributed.

So: **do not rewrite history on this.** It is John's to rule on, it is recorded here so it is
not rediscovered as a new finding, and the honest position in the meantime is that the tip
obeys the rule and the history does not.

#### DECIDED by delegation 2026-11-02: do NOT restructure the repository for step 4

Delegated with three constraints that were not mine to relax. The decision is to change no
paths, and it is a decision rather than inaction: the obvious restructuring was considered
and is worse than what is here.

**The candidate was moving each Dockerfile into its own build context** — `services/<name>/`
— which would end the Dockerfile-outside-its-context wiring, let each ignore file be a plain
`.dockerignore` at a context root, and remove the `../../` in `compose.yaml`. Rejected for
three reasons, in order of weight:

1. **It would put the release's reviewed packaging inside the directory step 4 assembles.**
   The assembly would then have to avoid overwriting two files it is otherwise free to fill,
   and the packaging would stop being reviewable independently of the source. `deploy/` holds
   the packaging and `services/` holds the assembled tree; that separation is what lets the
   Dockerfiles be reviewed before the source they will build exists, which is the position
   this release is actually in.
2. **There is no defect to fix.** The wiring was exercised on 2026-11-02 through
   `docker compose build` — both build definitions loaded, both contexts transferred, in one
   invocation. It is the part `compose.yaml` itself calls most likely to be wrong at step 5,
   and it is now the part that has been run.
3. **It would require moving each ignore file with its Dockerfile and re-proving the bound**,
   which is one of the three constraints. Paying that cost to fix nothing is the wrong trade.

**The `skills/` obligation cannot be fixed by any layout.** The directory one Dockerfile
needs and the manifest it needs were measured in different private trees. That is a fact
about the sources, not about where files sit here, so no restructuring makes the assembly a
copy of one directory.

**What was actually missing, and is now written instead.** Four files decided what each
context must contain — two Dockerfiles and the two ignore files beside them — so an
assembler had four places to reconcile and no single statement of the target.
`deploy/README.md` now carries that layout once, with the deny-then-readmit list, the
verification commands,
and one precondition worth repeating here because it is silent in both directions:

> `COPY *.py ./` is top level only, and the ignore file's `!*.py` is top level only too. A
> router module in any directory other than `backends/` or `skills/` is therefore dropped
> **twice** — excluded by the ignore file and named by no `COPY` — with no build-time error.
> It fails at import, inside the container, after a green build. The layout assumes the
> router's modules are flat; the ruled tree is consistent with that, but that is one
> snapshot rather than a guarantee, so it is a precondition to check at step 4. Adding a
> third package directory needs a `COPY` group and an ignore-file admission **together**;
> adding one without the other is silent either way.

## Rules that outlive the release

- **No credential, key, token, address or hostname from the private deployment appears in
  this repository.** Configuration is described by example files with placeholder values.
- **The private archive's history is never published**, in whole or in part, and is never
  this repository's history.
- **No claim in the README or in release material that the code here does not support.**
- **Verification is never self-reported.** A change is reviewed by something other than
  whatever produced it.
- **Describe a redaction by its SHAPE, never by quoting the before-and-after literal.** A
  commit, comment or document that records the removal of a value by showing the value
  republishes it, in an object that outlives the removal — and a message is not reached by
  a rewrite aimed at trees. "A last-octet mask became a documentation-range mask" carries
  everything a reader needs; the pair of literals carries the value as well. This is the
  rule that `b465f4a` broke while obeying the first one, which is why it is written here
  and not left as a lesson in a commit nobody will re-read.

## The gate audit of 2026-11-03, and what it found

Every check in `.github/workflows/ci.yml` and `tools/` was read against two questions, and
**nothing was changed while reading**: a sweep that fixes as it goes cannot afterwards say
how many checks were sound, and that number is the point of the exercise.

1. Is a non-zero exit anywhere read as a **verdict**, when it could also be a **crash**?
2. Does a control exercise only a **subset** of its subject's arguments, inputs or
   environment — so that it cannot fail the way its subject fails?

**23 checks audited: 13 sound, 1 weak, 9 carrying a defect.** Nine distinct defects, one of
which (D) accounts for four of those nine rows.

The result is lopsided and the shape of it matters more than the count: **every defect is in
`ci.yml`, and the hook is clean.** `tools/git-hooks/pre-push` was rewritten on 2026-11-02 for
exactly this class of fault. `ci.yml` carries the same control, written the same way, and was
not revisited — so the fix landed on one of two instances of one defect. That is the
generalizable lesson here, and it is why this audit was asked for as a sweep rather than as a
second look at the hook.

### The nine findings

**A — `ci.yml`'s canary reads a crash as a fired canary.** `prove the scanner fires` treats
any non-zero exit as "the planted credential was flagged". Measured: gitleaks exits **1** both
when it finds a secret and when it cannot write its report, so the two are indistinguishable
from the exit code. A stub scanner that finds nothing and exits 1 makes the step print
`control ok: gitleaks flags a generated known-positive` and exit 0. The same stub makes the
hook refuse, by name, with the reason. Proposal: classify by report shape, as the hook does.

**B — that canary runs a subset of its subject's arguments.** The gate passes
`--report-format sarif --report-path`; the control passes neither. This is verbatim the
asymmetry the hook's own comment records as having been worse than useless. Proposal: give
the control the gate's reporting arguments. A and B are one row and one fix.

**C — a step named for coverage it does not have.** `scan working tree and full history`
runs `gitleaks detect --source`, which traverses **history only**. Measured: an uncommitted
credential exits 0 under `--source` and 1 under `--no-git`. On a clean CI checkout the
working tree is a subset of history, so the **effect** is correct and nothing is unscanned —
but the name asserts a check that did not run, which is the defect the hook was corrected for
in the same breath. Proposal: rename. Do not add `--no-git` to a gate; see H7 below.

**D — four skip conditions that a broken checkout satisfies.** `byte-compile python, if any`,
`run tests, if any`, `the example env files must be GENERATED` and `the in-network profile
must not contain loopback` each skip, green, when they cannot find their subject, with no
presence assertion first. This is the `validate compose` defect of 2026-10-27, which printed
`no compose file yet - skipping` while a syntax error shipped. It is now **strictly** a
false-green path, because the tree does contain python, 87 tests, a resolver and a profile: in
a healthy tree those branches are unreachable, so reaching one means something is wrong and
the step says "expected pre-source". Proposal: the presence guard the `images` job already
uses — assert what cannot be absent, then skip only on what legitimately can.

**E — `if grep` reads grep's error as a clean result.** The loopback check. Measured: grep
exits **2** on an error and `if grep` treats that as no match, so an unreadable profile
reports `no loopback in the in-network profile`. Proposal: branch on the three statuses.

**F — a control whose comment claims more than its loop checks.** `profiles/compose.env must
actually reach the router` says "the three router URLs are hardcoded in compose.yaml ON
PURPOSE and MUST keep overriding the file" and then iterates **two**, omitting
`RAMEAU_ROUTER_CHAT_URL`. `compose.yaml` hardcodes all three. Severity is genuinely low —
`shared/test_resolver.py` asserts the omitted one — so the defect is the overclaim, not a
coverage hole. Proposal: add the third to the loop.

**G — `|| true` swallowing a read error, in the check added for this very class.** `every
script must be executable IN THE INDEX` does `head -c 2 -- "$f" 2>/dev/null || true`.
Measured as an unprivileged user: an unreadable file passes `[ -f ]`, `head` fails, the
substitution is empty, the shebang test is false, and the file is **skipped silently** — and
not counted, so the `scanned -eq 0` backstop does not see it either. This is mine, and it is
the same `|| echo '?'` shape that was removed from the hook two days earlier. Proposal:
distinguish "not a script" from "could not be read", and fail on the second.

**H — that check has no control.** Nothing plants a `100644` file with a shebang and confirms
it is flagged. The `scanned -eq 0` assertion proves the loop read *something*, which is a
partial control and not the same thing. Recorded as an obligation rather than a defect: the
check is correct today by inspection, and an uncontrolled check is weaker than a controlled
one without being wrong.

**I — `export` masking a failed command substitution.** `build both images` runs
`export RAMEAU_COMMIT="$(git rev-parse --short HEAD)"`. Measured: `export V="$(false)"` exits
**0** under `set -euo pipefail` and leaves `V` empty, where the bare assignment `V="$(false)"`
exits 1. So a failed `rev-parse` yields an empty value, `${RAMEAU_COMMIT:-unknown}` resolves
to `unknown`, and the image is labeled with a plausible wrong provenance instead of the build
failing. Proposal: assign, then export.

### The one weak check, recorded as weak rather than as a defect

`validate compose`'s required-variable control asserts that the stack refuses to resolve with
`RAMEAU_OLLAMA_URL` unset, by treating any non-zero `docker compose config` as confirmation.
Measured: it prints `control ok` for a compose file that does not mention the variable and does
not parse. But it correctly **fails** for a parseable file that has no required variable —
which is the direction the control exists to protect — and the gate on the next line catches
the unparseable case, so there is no green anywhere. It certifies for the wrong reason without
certifying a falsehood. Proposal, optional: match the interpolation error text.

### Two things this audit deliberately does not propose

- **The advisory working-tree pass stays advisory.** `--no-git` reports untracked *and*
  gitignored files, so a local `.env` — the file `.gitignore` exists to keep out — would
  refuse every push. A gate people disable protects nothing. It has no control, and an
  advisory pass needs none; it is the only check here whose correct form is "warn and
  proceed", and it must not be promoted on the strength of appearing in a defect list.
- **The hook scanning all local history rather than the pushed refs.** It ignores the ref
  information on stdin, so a finding on an unpushed local branch refuses the push. That
  over-blocks, which is the safe direction, and narrowing it would trade a false refusal for
  a possible miss. Left as it is, named so it is not rediscovered as a defect.

### The obligation this leaves

The nine fixes are **not in this change**, by instruction: the audit is the deliverable and a
verdict per check is only meaningful if it predates the edits. They land next, A and B
together, and each one carries the measurement recorded above rather than a fresh assertion.

### All nine discharged, 2026-11-03

Every finding is fixed, and each fix was shown to FAIL before being called done. Nine of the
ten arms below run the OLD step from `main` against the same condition, because a fix whose
defect cannot be reproduced on demand has not been shown to fix anything.

| # | arm | old step | new step |
|---|---|---|---|
| A | crashing scanner, no report written | `control ok …`, exit **0** | refuses: "crashed rather than found the canary" |
| A | scanner misses the canary (exit 0) | fails | fails: "did not flag a generated known-positive" |
| B | — | control passed neither reporting argument | control passes the gate's `--report-format sarif --report-path` |
| C | — | *no behavioral arm: this is a rename* | step now named `scan every object in full history` |
| D | each of the four subjects deleted | skips green, "expected pre-source" | fails, naming the file |
| E | profile unreadable (`grep` exit 2) | `no loopback …`, exit **0** | fails: "an ERROR rather than a verdict" |
| F | `RAMEAU_ROUTER_CHAT_URL` pointed at a wrong host | passes, exit **0** | fails, naming the variable |
| G | two tracked scripts, one unreadable | `scripts checked: 1`, `ok: every tracked script is executable`, exit **0** | fails, naming the unreadable file |
| H | `scan_modes` mutated so it cannot flag a mode | *no control existed* | its own control fails: "expected exactly 'not-executable.sh'" |
| I | `git rev-parse` fails | exit **0**, `RAMEAU_COMMIT` empty | exit 128 at the assignment |

Three things the arms changed about the audit's own conclusions, recorded because a finding
that survives testing unaltered is the exception rather than the rule:

- **G is less severe than the audit said, and more severe later.** With the hook as the only
  shebang file, the `scanned -eq 0` backstop catches an unreadable one by luck. Measured with a
  second script added: the old step prints `scripts checked: 1` and `ok: every tracked script
  is executable in the index` and exits 0 — a success report about a file it never read. So the
  defect is latent today and real from step 4, when more scripts arrive.
- **Two of my own D fixes carried a guard that could not fire.** The first version asserted an
  anchor and *then* checked for a contradiction between the anchor and `find`; since the anchor
  is itself a `.py`, `find` always matches it and the branch was dead. Removed rather than
  shipped — a guard incapable of failing is the defect this change is about. Found by running
  the arm, not by reading the diff.
- **Two step names were also wrong, by finding C's own argument.** `byte-compile python, if
  any` and `run tests, if any` no longer have an "if any": they assert their subject. Renamed,
  and the workflow header's claim that the build steps "pass on an empty tree" is now scoped to
  the `images` job, which is the only one whose subject legitimately has not arrived.

Not changed, deliberately: the advisory working-tree pass, the hook's history scope, and
`validate compose`'s weak control, each for the reason recorded above.

## The step-4 preflight, 2026-11-03

Everything above this line that places an obligation on step 4 was enforced by nothing. Each
was measured, each is correct, and each depended on a human reading a 900-line document at
the one moment it matters. That is the weaker half of a gate — the same shape as the
executable bit before `28f7c82`, generalized to every other obligation in this document.

`.github/workflows/ci.yml` now carries a `step-4 preflight` job that asserts them in one
place and reports exactly one state by name. The executable-bit check is **folded into it**
rather than left standing in `build`, so one job reports one state; **Finding G of the gate
audit is therefore discharged by this job and is no longer separately latent.**

| state | meaning | result |
|---|---|---|
| `NOT ASSEMBLED YET` | `services/` absent; repository obligations hold | pass |
| `NOT ASSEMBLED YET, AND VIOLATED` | `services/` absent, but a repository obligation fails **now** | fail |
| `ASSEMBLED AND CLEAN` | `services/` present, every assertable obligation holds | pass |
| `ASSEMBLED AND VIOLATED` | `services/` present, at least one fails | fail |

The fourth name is a departure from the three the brief asked for, and the reason is a defect
the arms caught in the first version: with only three states the job failed solely on
`ASSEMBLED AND VIOLATED`, so a tracked GPL `.jar`, a model weight, a `100644` script or a
displaced ignore file was **listed as a violation and then exited 0**. The job printed its
findings and waved them through — the shape `2f30729` corrected in the hook. Three states are
right about *assembly*; they do not cover a live defect found before step 4.

**What it asserts.** Five hold with or without the source: the ignore files sit where Docker
reads them (**the location, not mere existence** — a rename or a lone `git mv` disarms every
pattern silently); no `.jar`, because a GPLv3 artefact in an Apache-2.0 release is a license
conflict; no model weights; `NOTICE` exists the moment any font is tracked, which couples two
things this document could previously only ask a reader to remember; and every tracked
shebang file is `100755` in the index, with its control.

Seven more need the assembled source and are **named and reported DEFERRED** until it exists,
never counted as satisfied: every router and portal `COPY` source present including
`nginx.conf`; `backends/` and `shared/` carrying modules; `skills/` ABSENT and named by
no `COPY` (B8, which replaced B2's inverse assertion when the directory was cut);
`uvicorn[standard]` rather than bare `uvicorn`; nothing credential-shaped anywhere in either
context; and **the flat-modules precondition**, which is the one worth having — a router
module outside `backends/` or `shared/` is dropped twice, by the ignore file and by no `COPY`
naming it, and fails at import after a green build.

An eighth item, the size the ignore files hold back, **reports rather than asserts**. There is
no byte ceiling, because this repository cannot derive one and an invented figure is what the
withdrawn "131" was. Enforcement is the location assertion plus the `images` job, which
transfers the context for real.

**Three obligations it cannot assert, which therefore belong to step 5 and are named in its
own output** rather than passed over: the four runtime JSON files, absent by design and
unhostable in CI; `docker/.env.example`, which must be read line by line because it entered
the release set on its filename alone; and the acceptance procedure itself, whose
delegated-leaf step is suspended below.

**One thing the preflight cannot fix, recorded instead.** "No stub survived" is not directly
assertable: nothing distinguishes a stub from assembled source by inspection. What the job
does instead is make the distinction irrelevant — a `services/` that satisfies all seven
source obligations is not a stub in any respect the build cares about. Relatedly, the
protection that kept stubs out of this repository during development was
`.git/info/exclude`, which is **local and does not travel**; `.gitignore` carries no
`services/` rule deliberately, because a rule that must be *removed* at step 4 is the same
hazard as an obligation that must be remembered.

## The delegation's real shape, re-measured 2026-11-03 — NOTHING ADOPTED

Reported by the session that can read the private tree. Counts and line counts only; no
source, no values, and the two module names were already public in this document.

```
bifrost_delegate.py                  774 lines
igor_tool_loop.py                  2,141 lines
local closure reachable from them     10 modules, ~5,360 lines
imported-but-absent modules            0      <- SELF-CONTAINED
new third-party requirements            2      fastmcp, mcp
already in the release manifest         3      httpx, pydantic, prometheus_client
tests referencing the mechanism        23
```

**The zero is the figure that matters.** The options table above said this path pulls in an
entangled sibling tree, four more packages and eight modules imported without being present.
That was read off a stale snapshot and is wrong about what actually runs: a port would be a
copy of ten self-contained modules plus two public PyPI requirements, not a rewrite. The
engineering question is substantially smaller than this document implied, which is why the
row is corrected rather than left to be rediscovered.

**And the real constraint is not engineering at all.** Both seed modules are rule-1 protected
on the private side, so a port publishes protected internals. It is a **disclosure** decision,
not a difficulty one — still John's, but for a different reason than this document gave. A
reader who concluded "too entangled to be worth it" would have been reasoning from a figure
that no longer holds.

### What the release would have to do to accept it, so the port is mechanical

Answerable now, without the code:

- **Manifest delta: two lines.** `fastmcp` and `mcp`; the other three are already in. The
  form is not decided here because floors-versus-pins is still John's. Both names must be
  read from `importlib.metadata.packages_distributions()` in an environment where they are
  installed — never from recall — which is the standing rule for this manifest and not a
  comment on these two packages.
- **The router ignore file: possibly nothing, and the preflight now says which.** It denies
  `**` and re-admits named paths, and `!*.py` already covers any module landing flat. A new
  package directory needs a `COPY` group **and** a `!dir/` plus `!dir/**` admission
  *together* — and those `!` lines must go in the re-admit block, **before** the
  never-under-any-circumstances block, because an ignore file takes the **last** matching
  pattern and `.env`, `*.pem`, `*.key`, `.netrc`, `.git-credentials` must keep winning. The
  flat-modules assertion in the preflight is exactly the question this turns on, so after
  step 4 the answer is measured rather than assumed.
- **The 23 tests: into the repository, not into the image.** The ignore file denies `tests/`,
  `test_*.py` and `*_test.py`, so they cannot reach the build context by design, and the
  repository already tracks a test suite. Their own test-time dependencies are not among the
  figures above and are unmeasured here.
- **Acceptance: leg 1 changes, legs 2 and 3 do not.** Leg 1 rests on every requirement
  resolving at module scope before the app can answer. `bifrost_delegate.py` is read off disk
  with `ast` and imported by nothing, so `fastmcp` and `mcp` would be reached only when a
  delegated leaf actually runs — and a 200 would stop discharging the manifest. The
  consequence is precise: **the suspended delegated-leaf criterion un-suspends rather than
  being replaced**, which is why it was suspended and not deleted. Legs 2 and 3 test a real
  completion and the runtime config, neither of which this touches.

**Nothing here is adopted.** The ruling is John's, the recommendation in the options table is
unchanged, and the only thing that has changed is that one of its three rows was wrong.

## Dispositions carried forward, 2026-11-03

- **Finding G** — discharged by the step-4 preflight, which absorbed the executable-bit
  check. Not separately latent any more.
- **The weak check stays weak.** `validate compose`'s required-variable control still
  certifies for the wrong reason, the preflight does not touch it, and its label is
  unchanged. It was not relabelled on the strength of unrelated work landing.
- **Fifteen merged branches** cannot be deleted from this session: the device-trust check
  refuses it. Named once, needing no measurement, and not this document's to resolve.

## The matcher sweep, 2026-11-03

Three times now a check in this repository has reported a clean verdict because its matcher
could not match its subject: the secret canary printing `? finding(s)` for a scan that had
crashed; a count of checks that never ran read as a verdict; and B4's `find`, where `*`
crossing a `/` in a `-path` glob made the preflight's most valuable assertion inert on the
day it merged. The third appearance makes it a class rather than an incident. **An empty
result is not an absence**, and the common element every time is a pattern whose failure to
match is silently read as the absence of what it was looking for.

So every pattern-based matcher in CI now has a planted positive **and** a planted near-miss,
and each reports by name. The near-miss is not symmetry for its own sake: a matcher that
flags everything prints `control ok` exactly as loudly as one that flags nothing.

### What the sweep covered, and what each plant found

Discovered by sweeping `.github/workflows/ci.yml` for `find`, `grep`, `git ls-files`, `jq`,
shell globs used in a decision, and `case` dispatch. **Twenty-one matchers, in four jobs.**

The denominator matters, and the first version of this section got it wrong: it said twelve,
which is the number of step-4 OBLIGATIONS, not of matchers. Corrected the same day, from the
code rather than from memory. The basis for 21: each distinct pattern that decides something,
counted where it is defined — so the three `git ls-files` pathspecs are three, the two
`uvicorn` regexes are two, and the counter and its printer are two. `ci.yml` carries 15
`matcher:` report statements and prints 16 per run, because the ignore-pattern report sits in
a function called once per service. A sweep without its denominator is not a result, and a
sweep with the wrong one is worse.

`tools/git-hooks/pre-push` is a gate with matchers of its own but is not called by CI; its
gitleaks invocation is the same one the `secrets` job plants against, and its own
crash-versus-verdict classification was corrected on 2026-11-02.

| # | matcher | serves | positive | near-miss | found |
|---|---|---|---|---|---|
| 1 | gitleaks ruleset | `secrets` | AKIA + 16 random | AKIA + 8, AKIA + 16 identical, prose | the first near-miss was **flaky** — see below |
| 2 | loopback regex | `build` | `127.0.0.1` and `localhost`, one file each | `192.0.2.1` (TEST-NET-1), a documentation host, `127x0y0z1` | sound; and `127.0.0.11` matches, correctly |
| 3 | `grep`'s three-way exit | `build` | a directory as the target → status 2 | — | sound |
| 4 | jq key selector | `build` | a key that is set | a key that is missing, a key that is empty | `//` does **not** fire on `""` |
| 5 | jq blank-value selector | `build` | `RAMEAU_` empty and null | `OTHER_EMPTY`, which is empty and not reported | sound |
| 6 | Apache license substring | `build` | the Apache header | MIT, GPL, lower case | sound |
| 7 | router ignore patterns | `images` | 8 re-admitted paths | 24 denied paths | **a credential hole — see below** |
| 8 | portal ignore patterns | `images` | 12 re-admitted paths | 20 denied paths | **the same hole, wider** |
| 9 | `*.jar` pathspec (A2) | `step4` | `.jar` at depth 3 | `notajar.jarx`, a file named `jar` | sound, reaches any depth |
| 10 | weights pathspec (A3) | `step4` | `.gguf`, `.safetensors` at depth | `notes.gguf.txt` | sound |
| 11 | fonts pathspec (A4) | `step4` | `.woff2`, `.ttf` at depth | `fontlist.txt` | sound |
| 12 | shebang + index mode (A5) | `step4` | a 100644 shebang file | a 100755 one, and a non-script | sound; this pair predates the sweep |
| 13 | stray flat-module find (B4) | `step4` | modules at depth 2 and 3 | top level, `backends/`, `skills/`, `tests/`, `test_*.py`, `*_test.py`, `__pycache__/` | sound **after** the fix it was shipped without |
| 14 | top-level `*.py` count (B1) | `step4` | a module at the context root | a `.py` one directory down, not counted | sound, `-maxdepth 1` in force |
| 15 | `*.py` count (B2) | `step4` | a `.py` under `skills/` | a Markdown-only tree | sound |
| 16 | non-empty directory (B2, B3) | `step4` | a tree of empty directories reads EMPTY | a tree with a file reads NOT-EMPTY | sound; one matcher, two checks |
| 17 | credential-shaped find (B7) | `step4` | `.env`, `.env.*`, `id_rsa`, `*.pem`, `*.key` at depth | a file named `env`, `key.txt`, `main.py`, `keynote.md` | sound |
| 18 | bare-`uvicorn` regex (B5) | `step4` | plain, pinned and marker forms | extras, another distribution, a comment | sound; anchors survive the quoting |
| 19 | `uvicorn`-extras regex (B5) | `step4` | `uvicorn[standard]`, pinned or not | bare, another distribution, a comment | sound; the escaped `[` survives |
| 20 | violation counter | `step4` | sets of size 0, 1, 3 and 5, both separator shapes | — | the recorded reason for the old defect was **wrong** |
| 21 | violation printer | `step4` | a set of size 3 prints 3 lines | — | sound; asserted against the counter |

`grep`'s three-way exit is the loopback matcher's third branch rather than a matcher of its
own, and is counted and planted separately because reading it as a verdict was finding E.

**Every plant runs on every push, with or without a source tree.** That required removing the
`if:` from the step that owns B1–B7: the matchers are defined once, exercised against planted
trees always, and pointed at the real source only when it exists. The obligation accounting is
unchanged — with `services/` absent nothing is asserted and nothing is counted as checked,
because a matcher control passing is not an obligation being satisfied.

### Finding: both ignore files' credential blocks were matched against one path segment

Measured with a planted context, `FROM scratch`, `COPY . /ctx/` and `--output type=local` on
docker 29.9.2, and re-measured by the `images` job on every push:

- **router**: `backends/.env`, `backends/leak.pem`, `skills/leak.key` and `backends/sub.log`
  were all transferred into the build context.
- **portal**: `src/.env`, `src/leak.pem`, `public/leak.key` and `src/sub.log` likewise.

A single `*` in a `.dockerignore` pattern does not cross a `/`, so `.env`, `*.pem`, `*.key`
and `*.log` denied the context root and said nothing about anything below it — while
`!backends/**`, `!skills/**`, `!src/**` and `!public/**` re-admit those subtrees in full. The
block whose own comment reads *"never, under any circumstances … so that a future edit which
re-admits a directory cannot sweep one of these in as a side effect"* was in exactly the state
it was written to prevent. `**/__pycache__/` and `**/*.pyc` were the only two entries written
with `**/`, which is precisely why they were the only two that held at depth.

The consequence is not confined to the context. `COPY backends/ /app/backends/` and
`COPY skills/ /app/skills/` copy whole directories, so those router files reach the published
image. The portal's is worse: Vite copies its publicDir **verbatim** into the build output, so
with `publicDir` left at its default a `public/leak.key` becomes `dist/leak.key` and nginx
serves it. `vite.config.js` is not in this repository and arrives with the context, so that
default is an assumption rather than a measurement — **step 4 must read it.**

`**/P` also matches a top-level `P`, measured, so the generalized patterns replace the bare
forms rather than joining them.

**What was deliberately left top-level only**, with the reason, because denying too much is
the worse failure here: `tests/`, `test_*.py` and `*_test.py` in the router, and `assets/`,
`index-*.js`, `index-*.css`, `dist/`, `*_fixed.jsx` and `*_v2.jsx` in the portal. `src/assets/`
is Vite's ordinary home for imported images and `**/assets/` would drop it; a
`**/test_*.py` that dropped an imported `test_utils.py` would fail inside the container after
a green build, which is the failure class B4 exists to prevent. The preflight's B4 comment
said these were "denied deliberately"; that is true at the context root and **not** true one
directory down, and B4's exclusions remain correct for a different reason — such files arrive
rather than being dropped twice.

### Two corrections to this repository's own record

1. **The violation counter's recorded defect was mis-stated.** The note in `ci.yml` said a
   single violation would count as zero under `wc -l`. Measured: `|one` counts 1 under both,
   because the leading separator supplies the missing newline, and every list built by `v()`
   and `d()` carries one. The list that does not is `src_deferred` — seven entries joined by
   `|` with no leading separator — so the figure that was wrong was the **deferred total**,
   which read 6. A deferred total that reads one short is a claim about how much is
   outstanding, printed by the step whose whole purpose is not to overstate what it checked.
   The planted sets now carry both separator shapes.
2. **The canary's near-miss was flaky in its first form.** A randomly generated body of the
   wrong length occasionally clears gitleaks' entropy threshold on an
   `aws_access_key_id = …` line. Observed failing once, on a clean repository, with a message
   blaming the matcher; an isolated loop of twelve runs produced none. The rate is not
   characterized and does not need to be — any nonzero rate disqualifies it, because a control
   that fails at random teaches people to re-run the job. Both near-misses are now
   deterministic and carry no entropy. Measured on gitleaks 8.21.2, all four files in one
   commit: `creds.txt` alone is flagged, rule `aws-access-token`, entropy 3.58, and AKIA
   followed by sixteen identical characters is not flagged at all — which makes it the sharper
   near-miss, rejected on entropy with the length and prefix correct.

Two further fragilities in that step were fixed while measuring it: the SARIF report was
written **inside** the canary repository and `git add -A` staged the previous run's copy on a
re-run — staging an artefact of the check into the subject of the check — and the scratch
directory was not removed first, so the first run and the second did not ask the same
question.

### One guard removed rather than shipped

A1's `test -f` on each `Dockerfile.dockerignore` **could not fire**. The `assert what cannot
be absent` step lists both paths and exits 1 when one is missing, so the repo step does not
run in the only case that branch existed for. Found by writing its arm: the mutation failed
the job one step earlier and the A1 message never appeared. Existence is now owned by that
step, in one place, and A1 asserts the half nothing else covers — the inert `.dockerignore`
name returning. This is the second guard-that-cannot-fail I have put into this job, and both
were found by arming rather than by reading.

## Arm coverage for the twelve obligations, 2026-11-03

All twelve are **ARMED**: for each, a mutation, the arm failing, and the correct state passing
again. None is DEFERRED and none CANNOT BE ARMED. B1–B7 are armed against a **transient stub**
built inside a throwaway clone and discarded with it — which is not the real source, and the
caveat on the preflight stands unchanged: the arms show each assertion *can* fire, which is the
strongest claim available before step 4, and is not the same as having run at the transition.

41 arms fire as expected. The full list is in the pull request that introduced them. Each arm
runs in a **fresh local clone** rather than in the working tree: the previous round's harness
leaked state between arms, and the fix was a full reset — which is a destructive operation that
should not be aimed at the real tree at all. The harness also reports a **mutation that itself
failed** as `MUTATION-FAILED` rather than scoring it as a pass; that caught one arm whose
`git add` was refused by `.gitignore`, which would otherwise have read as a check that fired.

## The byte ceiling: owner, trigger and command, 2026-11-03

**THE TRIGGER FIRED ON 2026-11-13 AND THE FIGURES ARE BELOW.** The measurement this section
asked for exists; the ceiling itself is still unset, and the difference between those two
statements is the point of the section. Measured on the first green `images` run after step 4
landed — commit `30ba18d` on `main`, every job green — with the provenance this section
demanded rather than the figures alone:

| service | `transferring context` | image | Dockerfile |
|---|---|---|---|
| router | **145.29 kB** | `rameau/router` 181 MB | 18.16 kB |
| portal | **862.58 kB** | `rameau/portal` 70.1 MB | 17.96 kB |
| shell-mcp | **15.41 kB** | `rameau/shell-mcp` 324 MB | 6.65 kB |

Measured on runner image `ubuntu-24.04`, docker **28.0.4**, buildx **v0.38.2**. A third
service exists that this section did not anticipate: `shell-mcp` landed with step 4.

**THE BASIS IS THE RUNNER, NOT A WORKSTATION, and that is not pedantry.** This tree is
assembled on Windows, where a CRLF checkout of an LF blob is larger than the blob. The router
context measures **145.80 kB** locally against 145.29 kB here — a 0.35% disagreement that
would have been invisible in a figure quoted without its instrument, and is the same
stat-versus-blob confusion this document already carries a section about. The portal's
862.58 kB is identical on both bases because its bulk is woff2, which no checkout rewrites.

**WHAT REMAINS IS A DECISION, NOT A MEASUREMENT.** A ceiling is a measured figure plus a
margin, and the margin is a judgement about how much growth is ordinary — which one run
cannot supply. One observation per service establishes no variance, so a ceiling written from
it would be a pin wearing a ceiling's clothes, red on the first legitimate addition. That is
the trap this section was created to avoid and it is not avoided by having a number at last.
So: the figures are recorded, the ceiling stays unset, and setting it wants either a second
basis or an explicit margin someone is willing to defend.

The paragraph below is the reasoning as it stood before the trigger fired, kept because it is
still the argument for why exact set equality is the better gate:

The context grows when `services/` lands, and a ceiling pinned against today's
stub figures would go red on exactly the growth it exists to permit. A figure invented to make
a gate green is what the withdrawn "131" was.

What replaces the floor the brief asked for is **exact set equality**, asserted by the `images`
job against a planted context: every re-admitted path transferred, every denied path not. That
is strictly stronger than a floor — an ignore file that started matching too much fails by
name rather than by a margin — and it invents no number.

- **Trigger**: the first run in which `services/router` and `services/portal` both exist, so
  that `docker compose build` actually transfers a context.
- **Command**: the `images` job now runs `docker compose -f deploy/compose.yaml build
  --progress=plain`, and buildkit's `transferring context: <N>B` line for each service is the
  figure. Plain progress is there for this reason: without it the line is collapsed and the one
  run that could supply the measurement would not record it.
- **Owner**: step 4. Take both figures from that first green run, record them here with the
  runner image and docker version they were measured on, and only then write a ceiling.

## The population is now derived, 2026-11-04

The sweep of 2026-11-03 reported **twelve** matchers and the real number was 21. The sweep's
own correction, pushed the same day, reported **21**. The census now derives the population
from the source, and the figure is **34**.

So the hand-typed number was wrong twice. Twenty-one was not merely superseded by this
round's additions: it was short by one at the time it was written. `ignore-pattern-probe` --
the listing inside the probe that enumerates a transferred context, whose silent failure
would make every ignore file look as though it denied everything -- existed and was not
counted, because the table had been built by reading the job rather than by asking it.

The arithmetic, so the figure can be checked rather than believed:

| where | count | what |
|---|---|---|
| `.github/workflows/ci.yml` | 20 | declared between `# MATCHER:` / `# /MATCHER` |
| derived from the tree | 2 | one per `Dockerfile.dockerignore`; the file's existence is its declaration |
| `tools/ci/census.sh` | 11 | the discovery instruments, each of which fails by returning an empty set |
| `tools/ci/arms.sh` | 1 | `output_says`, the harness's own verdict matcher |
| **total** | **34** | every one with an arm; 34 arms, 12 obligations, 12 obligation arms |

Thirteen of the 34 are new this round: the twelve instruments the census itself needed, plus
the one that was always there and uncounted. **A count about a set you own must be derived
from the set.** That rule, and not the number, is what this round installed.

### How the census resists being a list in disguise

Three legs, because a registry alone is a convention anyone can decline to follow:

1. **The registry.** `# MATCHER: <id>` … `# /MATCHER`, with unbalanced, nested and unopened
   markers each reported as their own error rather than absorbed.
2. **The construct census.** Every shell pattern-decision construct — `grep`, `rg`,
   `git ls-files`, `git grep`, any `find`, a `jq` program that selects, a `case` dispatch —
   must fall inside a declared span. One outside every span is an **UNDECLARED MATCHER**,
   reported with its file and line. This is what makes the registry non-optional.
3. **Two discoveries that need no registry at all.** Each `Dockerfile.dockerignore` in the
   tree is a matcher whose id is derived from its path, so a third service's pattern set
   cannot arrive without an arm; and every scanner invocation site must sit in a span, so a
   second scanner cannot either.

The files scanned, the workflow files and the jobs are all discovered too, and the counts are
printed. A census that hard-coded `ci.yml`, or a list of the two scripts under `tools/ci/`,
would be the same defect one level up — and the first version of this job carried exactly
that list before `scanned_files` replaced it.

The correspondence is asserted **by name**, and the two differences are different bugs:
**UNARMED CHECK** is a matcher nobody has shown can fail; **STALE ARM** is an arm naming a
matcher that no longer exists. Every number the job prints is the length of a list it built.

### Floors, not pins

Set equality by name is the gate. The floors — 34 matchers, 12 obligations — exist for the
one thing set equality cannot see: **deleting a matcher together with its arm satisfies every
comparison in the job.** A floor goes red only on a shrink, so the population grows freely,
where a pin would go red on exactly the growth the gate exists to permit. Lowering a floor
should need an argument in the pull request that does it.

### What the census found inside itself

Four of its own instruments collapsed grep's three exit statuses — which is **finding E of
this repository's own gate audit, four times over, inside the instrument built to prevent
it.** With 0, 1 and 2 conflated, a producer that legitimately found nothing returned 1,
`pipefail` propagated it and `set -e` killed the census step with **no output at all**:

- `scanner_sites` over a file carrying no scanner invocation — which is most files.
- `construct_hits`, and worse: with a directory as the target, `awk` failed, `grep` saw empty
  input and returned 1, and the whole thing read as "no constructs". A clean census produced
  by a failure to look. Both producers now assert the target is a readable regular file.
- `declared_ids` over a file with no tags. This one matters most: an **empty registry** is
  precisely the condition that would make every correspondence pass vacuously, so it has to
  be reportable rather than fatal.
- `obligation_ids`, both halves.

All four were found by their own arms, none by reading the code.

### A narrowing rejected on the measurement

The construct census over-reports: prose that merely names a construct — a failure message
reading "the two grep lines" — is flagged. A quoted-string heuristic was written to silence
that, and **measured against the three scanned files before being adopted.** It would have
dropped the two prose lines and **five real matchers** with them: the probe's transferred
listing, `has_no_files`, `obligation_ids`' own grep, and both containment helpers, each
because a quoted string appears earlier on its line. It was rejected on that measurement.

The policy is therefore written into the file: **the fix for a false positive here is to
reword the prose or declare a span, never to narrow the regex.** Two of this round's own
messages were reworded under it.

## Arms, committed and run, 2026-11-04

`tools/ci/arms.sh` — **70 arms, every one behaving as declared, in 53 seconds.** One command:

```
bash tools/ci/arms.sh            # or a literal substring to run one
```

Through three rounds the arms lived in a scratch directory and died with the session that
wrote them, which made every claim about them unverifiable by anyone else. It also meant the
seven source-dependent obligations were deferred in the weakest sense: **the work of writing
their arms was deferred with them.** Each of the seven now plants the minimal `services/`
shape, shows the obligation firing, and shows it passing once the fixture is corrected — so
step 4 runs a command instead of repeating a round of work, and the preflight's output says
so in those words rather than reporting a bare "deferred".

**The arms run in CI.** The census proves every matcher *has* an arm; it cannot prove the arm
still works, because existence and efficacy are different properties and a committed arm that
quietly stopped firing would satisfy the census perfectly. Nothing but running them closes
that.

### What running them found that reading would not

- **An arm that could not fire.** The violation-printer arm mutated `NF{print …}` to
  `NR>1{print …}` — which changes nothing, because these lists carry a leading separator, so
  `NR>1` drops only the empty first field and still prints three lines for a set of three. It
  now drops a non-empty entry.
- **An arm that mutated nothing.** The obligation-ids arm replaced `[vd]` with `[vz]`, which
  still matches `v`. It now drops `v`.
- **Four MUTATION-FAILED results**, every one a quoting layer between an arm definition and
  its anchor, including one anchor that was not unique — `awk 'NF{c++} END{print c+0}'`
  appears seven times in the workflow. The harness **reported** them rather than scoring
  them, which is the single property that makes it worth trusting: a mutation that itself
  failed is not a pass. Those five arms now carry base64-encoded anchors, which removes every
  quoting layer between the arm and the file.
- **One WRONG-REASON** that was a defective control message rather than a defective arm:
  removing `-maxdepth 1` makes `top_py_count` over-count, and the control said it "missed a
  top-level module". The message now reads correctly in both directions.

### What the first CI run of the arms job found

The job failed on its first run, and correctly: it drove the secret-scan canary step without
having installed gitleaks, which exited 127. Everything downstream behaved as designed — the
canary's own control reported *"exited 127 WITHOUT writing a report, which means it crashed
rather than found the canary"*, and the harness scored the arm **WRONG-REASON** rather than
counting it. But one arm reading WRONG-REASON for a missing binary is a far worse diagnosis
than the whole suite refusing and naming it.

So the harness now asserts its dependencies first and **fails closed** — git, python3 with
PyYAML, a reachable docker daemon, and gitleaks — for the reason `tools/git-hooks/pre-push`
fails closed: a harness that quietly skips the arms whose tool is missing manufactures the
appearance of coverage. The `arms` job installs the same gitleaks version the `secrets` job
does, because an arm exercising a different gitleaks than the gate would be testing a
different matcher.

### The three demonstrations the census rests on

Tagged `DEMO` rather than `ARM`, because they exercise the correspondence logic rather than a
matcher, and an arm naming no matcher is itself a failure:

- a matcher added with no arm → **UNARMED CHECK**, by name;
- an arm naming a matcher that does not exist → **STALE ARM**, by name;
- a pattern-decision construct outside every span → **UNDECLARED MATCHER**, with file and line;
- a matcher and its arm deleted together → **POPULATION SHRANK**, which is the only thing that
  sees it.

## BUILDKIT TOO OLD is its own state, 2026-11-04

The context probe's inability to run is now reported under its own name, never under the name
it uses for a finding. A probe that cannot look and a probe that looked and found something
must not reach a reader the same way — that is the defect class this repository has chased
through three rounds, and an instance of it inside the instrument that found the others would
have been a poor joke.

It is **not a version comparison.** `--output type=local` with the plain docker driver was
measured working on docker 29.9.2 / buildkit v0.34.0 and on the GitHub runner; the version at
which it became available is not something this repository has measured, so gating on a number
would mean inventing one — the mistake the withdrawn "131" and the withdrawn byte ceiling both
were. The **capability** is tested instead: a one-file context through the same exporter,
round-tripped and checked, before any pattern set is read. A success that produces no file
fails too, because a silent export would make every pattern set look as though it denied
everything.

## The byte floor: its shape, settled in advance, 2026-11-04

Whichever way the numeric floor is ruled, the shape does not need deriving again:

- **Exact set equality stays, regardless.** It fails by name, invents nothing, and is strictly
  more informative than a margin. It is not replaced by a floor and not weakened by one.
- **If a floor is added it is a FLOOR, and it may go red only on a SHRINK.** The transferred
  context grows when the real source lands; a ceiling pinned to the first measurement would go
  red on exactly the growth it exists to permit. The live figure is printed beside it on every
  run.
- **It is set from the first real assembled build, never from a stub.** The stub-derived
  numbers were withdrawn for that reason. The source is the `transferring context: <N>B` line
  that `docker compose build --progress=plain` now writes into the `images` job's log; the run
  that supplies it is the first in which both `services/router` and `services/portal` exist.

Not implemented this round, by instruction. Recorded so that the ruling is the only thing
outstanding.
