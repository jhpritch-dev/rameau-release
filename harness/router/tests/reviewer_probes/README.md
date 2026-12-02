# Reviewers 1-5's probes, frozen (v1.1.0-rc12)

The independent reviews of v1.1 each ran their own probe scripts against the privacy filter, the mask and the
hold. Reviews 6-10 were frozen into the suite as corpora when they were fixed. Reviews 1-5 were fixed finding by
finding, and the reviewers' own scripts were not kept. rc12 recovered them from the review transcripts and keeps
them here verbatim, so each one keeps running against every later change.

`../test_rc12_reviewer_probes_1_5.py` runs each probe against this tree and compares what it prints with
`expected/`, recorded on rc12. If a probe's output changes, that test fails until `expected/` is re-recorded in
the same commit. The diff then shows exactly which case moved.

| probe | review | what it drives |
|---|---|---|
| `r1_zz_review_probe.py`, `r1_zz_review_probe2.py` | 1 (PR #26) | the hold on the real `/v1/chat/completions` path; the Gemini review tier |
| `r2_pf_probe.py`, `r2_zz_review_probes.py` | 2 (rc2) | filter cases; the hold under each strategy |
| `r3_filter_probe.py`, `r3_filter_probe2.py`, `r3_zz_review_probes.py` | 3 (rc3) | filter cases in both trees; the egress matrix, A2A and the system prompt |
| `r4_pf_probe.py`, `r4_pf_probe2.py`, `r4_mask_probe.py`, `r4_dup_header.py`, `r4_zz_reviewer_probes.py` | 4 (rc4) | filter cases in both trees, the mask, a repeated egress header, the P1-P11 probes |
| `r5_probe_filter.py`, `r5_probe_leak.py`, `r5_probe_fp.py`, `r5_zz_review5_probe.py` | 5 (rc5) | filter and leak-check cases, ordinary-text false positives, the real dispatch |

**Changes from the reviewers' text.** There are two kinds, and both show in the diff:

- Lines carrying a synthetic private address, internal hostname or home path end in a `# rameau-scan: allow ...`
  comment. These are fixtures: the probes test that the filter holds them.
- In `r4_mask_probe.py`, four lines that set endpoint URLs were removed, because they hit the maintainer
  deny-list. The suite's `.env.example` supplies the endpoints instead.

**Not frozen.** These scripts test the repository's mechanics, not the filter:

- r1's diff-line extractor;
- r2's socket guard;
- r4's suite runner, added-lines secret scan and vacuous-assert scan;
- r5's repository leak scan.
