# RAMEAU v1.2.0 — release notes

v1.2.0 follows v1.1.0, the first tagged release. It is a small release: a classifier fix, a
non-streaming parity fix, a circuit-breaker fix on one cloud path, and hardening of the CI
review script. It adds no feature and no configuration, and it does not touch the privacy filter, the
egress shapes, the transport guard or the offline guard: those four modules are byte-identical to
v1.1.0, so the matching of the masking and the hold is the same as in v1.1.

## Upgrading from 1.1

Two behaviors change with no new configuration.

1. **Classifier banding.** The multi-step indicators now match whole words and list items
   (both the published source and the image). Before, `then` matched inside "authentication",
   `stage` inside "backstage" and "staged", and `1.`, `2.`, `3.` inside "HTTP/1.1", "1.5" or "3.12", so
   a one-line question could score as multi-step and band higher than it should. After, those
   substrings no longer score. A prompt that contained one of them can now land in a lower band
   (fewer COMPLEX), and so on a different tier, than under v1.1. A prompt that really lists steps
   (`first ... then ...`, a numbered list) scores as before. Looser matches that remain, by design: a
   `1.`, `2.` or `3.` followed by a letter (as in "Python 3.x") or ending a sentence ("set it to 2.") still
   counts as a list item; `step` and `part` count before a whole number ("step 2") and not before
   "2fa" or "3d"; and `_1.` counts where the underscore starts a word, not inside `file_1.txt`. The "what does the ... say"
   knowledge-base pattern also needs word boundaries now ("what does theory say" no longer matches).
   If you pinned a band for a prompt shape, re-check it.
2. **An empty non-streaming reply at `length`.** In the published source, when a non-streaming
   reply stops at `finish_reason: "length"` while the model was still in its reasoning, v1.1
   promoted the reasoning side channel into the `content` field, so the chain of thought arrived as
   the answer. v1.2 returns empty `content` with `finish_reason: "length"` instead (the streaming path
   already did), and also empties a `content` that is the side channel verbatim. A client that read
   `content` at `length` and displayed it will now display nothing; raise `max_tokens` or read
   `finish_reason`.

## What is in v1.2.0

- **Classifier word boundaries** (both trees), as above; the two early returns that skip the NPU
  now carry the same `rule_signals`, `npu_reason` and `npu_conf_source` keys as the other
  returns (value `None`: the NPU was not asked).
- **Non-streaming `length` parity** (published source), as above.
- **TWO_PASS cloud review and the cloud breaker** (published source). The cloud review leg of
  TWO_PASS already refused on the privacy hold and the air gap. It now also refuses while the shared
  cloud breaker is open (the draft is delivered as the final answer, unreviewed), records a success
  when the cloud review answers, and records a failure when it raises. A refusal by the router's own
  egress gate is not counted as a cloud failure. A local review is unchanged. The breaker only
  trips on repeated cloud failures, so a deployment with a local reviewer sees no difference.
- **CI review script** (`harness/router/.github/scripts/ai_review.py`). The diff sent to a
  cloud model is scrubbed first: credentials, emails, tailnet and internal hostnames, private and
  CGNAT addresses and the user part of home paths become `<REDACTED:kind>`; counts are logged, values
  are not; `AI_REVIEW_SCRUB=0` turns it off. An empty model answer is a failure (next chain entry, then
  a failure marker file) instead of a header with no body. The script only writes that marker; no
  workflow in this repository reads it, so a workflow that wants the check to go red must test for the
  marker itself. This is a CI script, not part of the
  router, and the scrubber is a best-effort filter, not a guarantee. Shapes it does not catch:
  camelCase keys (`clientSecret`, `dbPassword`), subscript and call assignments
  (`env["X"] = "..."`, `add_header("Authorization", "Basic ...")`) and type-annotated assignments
  (`DB_PASSWORD: str = "..."`).
- **A docstring fix** in the autopilot module: it no longer says a network policy covers the exec service.
- **Version** 1.2.0 (`harness/router/version.py` and the image's `main.py`).

Each change has a test that fails on v1.1.0 and passes on this tree, and a control that passes on
both: `test_v2_classifier_boundaries.py`, `test_nonstream_reasoning_length.py`,
`test_v2_two_pass_breaker.py` and `test_v2_ai_review_scrub.py`.

## Not in v1.2.0

No `.github/workflows` change. The llama.cpp server backend, the display vocabulary, the web-search gate,
the reranker and the knowledge-graph tools of the private deployment are not part of this release.

## Known differences and gaps (carried over from v1.1, unchanged)

Nothing in this section was added, removed or reworded by v1.2 except this heading and this sentence: the lists below are v1.1's, and the README's "Known misses" is the full list.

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

The v1.1 suite is unchanged except for the four tests that pin the version string, and one
non-streaming test whose old expectation (promotion at `length`) is inverted. The new tests are named
above. The CI jobs, the deny-list and private-literal scans, gitleaks at CI's pinned version, and
`tools/check_claims.py` run on this tree as on v1.1.0.
