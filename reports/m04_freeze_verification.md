# M04 final annotation verification

The freeze is blocked on access to the two independent annotation sheets and the reconciled review CSV. The files available in the workspace are blank review templates. This finding describes the available files.

## Evidence verified

- The V2 snapshot contains 273 synthetic prompts, with 91 suggested labels per tier and 13 task categories. All 273 prompt hashes match the audit ledger by ID. The V2 candidate ordered-record SHA-256 is `494f98aea8800222f6ec2542904057beb702a33f6c57909a3cb6629eb32d57a4`. The V1 ordered-record SHA-256 is `e35b837c071d30cdd9f5d0cbf00a755834a84d24027be93b976db0f90a75fbe5`.
- The accessible `data/prompts_review.csv` matches the candidate snapshot by ID and candidate fields. Its file SHA-256 is `350845936a8da05aea80e42d065fdfb2a9a8a4eff80d8cb11a41bd77770ae4e7`. All 273 rows are `unreviewed`. This file records zero approved, changed, excluded, or needs-discussion decisions. Stale human approvals and the disposition of ambiguous prompts in the completed files could not be checked.
- The accessible `data/prompts_calibration.csv` contains 26 calibration and 13 double-review prompts. All 39 IDs are unique, and their prompt text matches V2. All 39 assigned-tier and reviewer-ID fields are blank. Neither independent submission was available. The verified denominator is zero paired judgments, so agreement and disagreements are unavailable. The number of gaps in the completed sheets is also unavailable.
- All six documented families pass the existing validator. The 266 candidate groups include 90 distinct groups with a suggested simple row, 91 with a medium row, and 88 with a complex row. A group can span tiers. These are candidate counts. The size and independence of the approved groups remain unverified.
- Candidate validation exited 0 with zero structural errors and warnings. The offline full regression suite passed 69 tests with no failures, skips or pytest warnings.

## Comparison and M05 handoff

The V1 and V2 suggested-label datasets each contain 273 rows, 91 per tier. Their fixed character-band in-sample matches are 84.98% and 71.43%, and the corresponding word-band matches are 75.46% and 65.93%. These are candidate diagnostics. Human-approved class and task distributions, length and keyword diagnostics, and comparison with V1 and V2 require the reconciled decisions.

Once the files are accessible, match both independent sheets to V2 by ID and exact text. Report paired coverage and disagreements by phase. Check disputed and ambiguous rows against the reconciled dispositions, validate exact candidate fields and grouping, and recompute diagnostics on approved rows only. Check per-tier group coverage before exporting. Preserve the independent sheets, the reconciled review and the manifest with the approved CSV. A separate routing benchmark still needs an overlap check when supplied.

No approved dataset or approved manifest exists from this verification. M05 training readiness remains pending.
