# M04 final annotation verification

## Frozen V3 training snapshot · 2026-12-07

Both teammates authorized the AI-assisted export. The six team decisions were applied only to the reconciliation copies after checking their IDs, opaque keys, exact prompt text and V3 text fingerprints. The submitted worksheets still match their original byte hashes below. The independent agreement remains **7 of 12 (58.33%)**. The final worksheet agreement on shared rows reflects reconciliation.

### Confirmed decisions

- **P063 / B130 · complex.** Tight probability bounds and examples attaining them require linked reasoning under dependence.
- **P088 / B100 · simple.** The task asks for one standard Python expression for the length of a supplied list.
- **P110 / B075 · simple.** The exclusive stop bound explains the off-by-one error and calls for one direct edit.
- **P176 / B136 · medium.** The answer applies two accounting rules to the same invoice and compares the resulting reporting periods.
- **P266 / B211 · medium.** The task asks for two practical alternatives and the conditions that make each suitable.
- **P051 / B131 · excluded.** The exact prompt asks when SQL projection preserves an equivalent result under bag semantics and requests a NULL counterexample. It supplies neither the queries nor the rewrite to evaluate.

### Export and verification

- **Version** `m04-v3-ai-assisted-95fa8d9c5a68`
- **Training data** [prompts_training_ai_assisted.csv](../data/prompts_training_ai_assisted.csv)
- **Manifest** [prompts_training_ai_assisted_manifest.json](../data/prompts_training_ai_assisted_manifest.json)
- **CSV byte SHA-256** `a2f3b5235f86722da88a036735cdc44485deef0a28a4b0292a1c87bbd660e982`
- **Ordered-record SHA-256** `95fa8d9c5a6830e0a4d2aec5d557a910851d2b532859993f2cf130f783a52f7a`
- **Candidate ordered-record SHA-256** `494f98aea8800222f6ec2542904057beb702a33f6c57909a3cb6629eb32d57a4`

The 272 eligible records contain **113 simple, 75 medium and 84 complex** prompts. There are **74 human-verified** labels (19 simple, 25 medium, 30 complex) and **198 AI-reviewed-only** labels (94 simple, 50 medium, 54 complex). P051 is the only exclusion. No unresolved annotations or `discuss` judgments entered the dataset. All seven initial AI tier disagreements have final human tiers. The regenerated annotation report's unresolved count describes the AI-only comparison.

The snapshot spans 13 tasks and 265 template groups. The definition task has 20 rows, and the other tasks each have 21. There are 112 groups containing simple prompts, 75 containing medium prompts and 82 containing complex prompts. Groups spanning tiers contribute to multiple counts. The six documented families retain their group keys, and both contrasts pass the existing export checks. The fixed character and word bands match 64.34% and 59.93% of the final labels in sample. These diagnostics measure label associations on the frozen corpus.

The existing dataset validator, annotation preparation command and authorized exporter succeeded. An independent readback confirmed manifest hashes, labels, provenance and exact eligible IDs. Structural validation returned zero errors and warnings. The full offline regression suite passed **77 tests**. A scratch checkout with Git line-ending conversion disabled preserved all nine checked byte hashes using the path-specific rules in `.gitattributes`.

### GitHub checkpoint and M05

After fetch, `origin/main` is `922190d`, the merge of the original M04 PR #1. The local feature branch remains at `dcf3cd3`, one commit behind `origin/feature/m04-prompt-dataset` at `66e86e4`. That remote commit adds Member 2's original worksheet. Its committed text matches the local original after CRLF-to-LF conversion. The local submission retains its original bytes.

After approval, publish the freeze in a follow-up PR based on `origin/main`, preferably from an isolated checkout. Review and stage the freeze artifacts explicitly, including the byte-preservation attributes and the original Member 2 submission. Review the local blank-template deletions separately and omit the unrelated untracked file. The main checkout was not switched, merged or rebased. The dataset prerequisite for M05 is complete locally. The freeze still has to land on GitHub main before M05 starts from updated main.

The project has no scikit-learn, NumPy or Joblib pins or installations at this checkpoint. M05 needs scikit-learn for TF-IDF and logistic regression, NumPy for numeric features and arrays, and Joblib for serialization. Pin and verify the Windows x64 CPython 3.11 environment during M05, including scikit-learn's SciPy and threadpoolctl dependencies. For one CPython 3.11-compatible scikit-learn release, the published dependency floors are NumPy 1.22, SciPy 1.8, Joblib 1.2 and threadpoolctl 3.1. Those are upstream minimums and no pins were selected or installed here. [scikit-learn 1.7.2 metadata](https://pypi.org/project/scikit-learn/1.7.2/)

## Original V3 reconciliation checkpoint · 2026-12-07

Both submitted worksheets passed assignment, exact prompt text, reviewer ID and decision validation. Each uses one consistent reviewer ID, and the IDs differ. Member 1 submitted 44 valid tier judgments. Member 2 submitted 43. Six Member 2 decision values have trailing whitespace that the existing validator trims. There are no missing rows, blank decisions, explicit exclusions or `discuss` decisions.

The submitted bytes remain at `data/completed_prompts_spot_check_member_1.csv` and `data/completed_prompts_spot_check_member_2.csv`. Their SHA-256 values are `65619df64b17a6ff2b4baa0fa345a8ae4b91263d29e7957c01590fb5b3b76ed3` and `5e87f9aee6128e424f364195a36a33827dacf7af9f9b26044779c778f8ecda51`. The working copies in `data/reconciliation/` preserve every required field. Member 2's extra `Column1` was empty throughout and was omitted from the working copy. All 273 prompt fingerprints and the ordered candidate SHA-256 matched V3. All six template families remain structurally valid.

### Agreement before reconciliation

The worksheets contain 75 unique prompts and 12 shared prompts. All 12 shared prompts have valid paired tiers. Seven match and five differ, for **58.33% raw human agreement** on this selected shared subset. Shared exclusions and unpaired rows are both zero.

- **P063 / B130** · Probability bounds with dependence. Member 1 medium, Member 2 complex. Member 1's note proposes complex.
- **P088 / B100** · Python expression for list length. Member 1 simple, Member 2 medium. This belongs to the cart contrast family.
- **P110 / B075** · Diagnose and correct the Python range boundary. Member 1 simple, Member 2 medium.
- **P176 / B136** · Cash versus accrual accounting with one invoice. Member 1 complex, Member 2 medium. Member 1's note proposes medium.
- **P266 / B211** · Delivery signature arrangements. Member 1 simple, Member 2 medium. Member 1's note proposes medium.

### Comparison with AI and suitability

- Member 1 matches AI pass 1 on 37/44 and pass 2 on 39/44. Against matching AI tiers, Member 1 agrees on 36/40, differs on four and reviewed four other prompts on which the AI passes differed.
- Member 2 matches AI pass 1 on 34/43 and pass 2 on 31/43. Against matching AI tiers, Member 2 agrees on 31/40, differs on nine and reviewed three other prompts on which the AI passes differed.
- The 70 currently consistent unique judgments are 17 simple, 23 medium, and 30 complex. Of the 63 with a matching AI tier, 55 agree and eight differ. Those eight are P018, P023, P041, P097, P147, P162, P202, and P242. The other seven are AI disagreements with a submitted solo human tier. These counts describe the spot-check submissions and may change during reconciliation.
- The earlier AI audit flagged ambiguity for P018, P029, P051, P083, P087, P101, P114, P150, P162, P233, P242, P251, P252, and P254. Each has a human tier in the submitted sheets. P051 still needs an explicit team suitability decision because the earlier AI audit proposed exclusion for a missing SQL comparison target, while Member 2 submitted complex.
- The JSON contrast has consistent simple tiers. The cart contrast grouping is intact and P088's final tier is pending.

The complete offline regression passed **77 tests**. The final V3 report, training CSV, manifest, effective corpus diagnostics and M05 readiness await the team's reconciliation and explicit export authorization. No human decision has been edited.

## Earlier V2 checkpoint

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
