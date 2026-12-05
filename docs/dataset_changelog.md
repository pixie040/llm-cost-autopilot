# M04 dataset changes

## m04-v1, rubric 1.0

The original candidate file was authored directly as a six-column CSV. Its first 15 rows were extracted as the seed. The builder generated the blank review CSV and JSON report without randomness. The original candidate, seed and review file are preserved under `data/baseline/`. The untouched original report is `reports/dataset_quality_v1.json`.

- Observed original CSV file SHA-256 is `485c194131d4b9464606975314d6baa76791c97bbf8129fd6dda8cec8092ff78`.
- Observed original report file SHA-256 is `e0ab80b9a5b6ade3a06ef759b20689154c6bf4cfe26038850a0f966308390585`.
- Ordered-record fingerprint is `e35b837c071d30cdd9f5d0cbf00a755834a84d24027be93b976db0f90a75fbe5`. It hashes the ordered six-field values after CSV parsing and survives changes to CSV quoting or file line endings.

## m04-v2, rubric 2.0

The revised CSV is also hand-authored by Codex and versioned as the deterministic build input. The builder derives the seed, diagnostics and fresh review or calibration files. It does not sample external datasets or rewrite prompts at runtime.

- All 273 original IDs were retained. There were 63 text revisions, 13 family reassignments and 203 unchanged records. There were no added or removed IDs and no tier changes. Several retained labels were flagged for human adjudication.
- The ordered-record fingerprint is `494f98aea8800222f6ec2542904057beb702a33f6c57909a3cb6629eb32d57a4`.
- `reports/dataset_issues.csv` records all 273 baseline IDs, editorial and heuristic flags, before/after groups and tiers, and each prompt's text SHA-256. Length and word-pattern flags identify candidates for inspection. They are not labels or reviewer decisions.
- P061 originally implied a real number immediately after 34. It now specifies consecutive ticket numbers. P156 and P168 supply source material needed for the requested rewrites. P192 replaces a misleading improvement claim with observed counts. P029, P083, P117, P134 and P254 are examples for adjudication, especially where information, assumptions or a tier boundary may matter.
- Longer simple requests now include relevant inventories, logs, or stated context. Shorter complex requests retain hard requirements such as bounded memory, partition safety, or statistical censoring. This improves representation of both patterns without adding trivial paraphrases to fill every cell.
- Six related families now contain 13 candidates. P238 and P244 are the Type A JSON contrast, where an equivalent Boolean object request changes in style and length. P088, P098 and P102 are the Type B cart-quantity contrast, where length lookup, a distinct rank and a bounded online median require increasing reasoning. Four operational and analysis families record shared context or constraints. `data/template_families.json` contains their membership and reasons. Singleton status and the absence of high token-overlap warnings cannot establish semantic independence.
- Existing V1 review rows were all blank. Candidate changes have new text fingerprints where applicable and cleared review fields. Future edits require archiving decisions before making changes and explicitly re-reviewing affected content. The validator rejects any mismatch between a review row and its candidate fields.

## Diagnostic interpretation

The same fixed character bands were used before and after. Counting the largest tier within each band gave 84.98% in V1 and 71.43% in V2. Fixed word bands gave 75.46% and 65.93%. Both use labels from the same rows being described. For example, the 160+ character band has 2 simple, 8 medium and 84 complex V1 rows, compared with 18 simple, 11 medium and 63 complex V2 rows. At 80–159 characters, complex coverage rose from four to 25. The majority-class baseline is 33.33% in both versions.

Task category has exactly seven candidates of each tier for every task in both versions. Domains were considered editorially but no separate domain field was collected, so this report has no domain counts. All sources are synthetic. Verb incidence shows `design` changed from 0 simple, 3 medium and 15 complex to 1 simple, 3 medium and 12 complex. `prove` still occurs only for complex examples, a partly legitimate association with proof tasks. Some formatting signals remain. In V2, multiple sentence markers appear in 29 simple, 38 medium and 69 complex rows. Bullet and code markers are sparse, and regexes for them are rough proxies. The report also lists frequent one- and two-word associations using the same minimum frequency and concentration criteria.

There was no grouped out-of-sample diagnostic, production model fitting or benchmark comparison in M04. Human review, a realistic contribution sample and a separate benchmark remain necessary. Do not infer model answer quality from any diagnostic.

## m04-v3, AI annotation layer on rubric 2.0

The candidate CSV, review CSV and candidate fingerprint are unchanged. The new layer stores two AI assessments and creates separate human spot-check sheets. The 266 provisional tiers contain 21 changes from the original suggestions. Seven disagreements are left unresolved and P051 is recommended for exclusion pending human adjudication. No training snapshot or human approval was created. [V3 team instructions](modules/M04/README.md) · [V3 quality report](../reports/dataset_quality_v3.json)
