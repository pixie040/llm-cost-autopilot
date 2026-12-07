# M04 team README — Prompt data and annotation

M04 prepares the prompts and difficulty labels for the future classifier. V1 created the candidate corpus. V2 improved prompt diversity, grouped related examples and added diagnostics for shortcuts such as length. V3 checked the labels twice with AI and gives the team a smaller set to review. The original candidate CSV, IDs, fingerprints, strict review records and earlier member sheets are preserved.

**Current status:** The team authorized and froze the 272-row training dataset locally. Seven of 12 shared judgments matched independently. The team reconciled the five differences and excluded P051. The freeze follow-up still needs GitHub approval before M05 starts on main. [Training CSV](../../../data/prompts_training_ai_assisted.csv) · [Manifest](../../../data/prompts_training_ai_assisted_manifest.json) · [Verification report](../../../reports/m04_freeze_verification.md)

## Find the files

- [Labeling rubric](../../labeling.md) explains how to choose simple, medium or complex. Judge the reasoning needed for the answer. A long prompt may only need a direct lookup.
- [Member 1 submission](../../../data/completed_prompts_spot_check_member_1.csv) has 44 rows. [Member 2 submission](../../../data/completed_prompts_spot_check_member_2.csv) has 43. Preserve these original submissions and record final decisions in the [Member 1 working copy](../../../data/reconciliation/prompts_spot_check_member_1.csv) and [Member 2 working copy](../../../data/reconciliation/prompts_spot_check_member_2.csv).
- [Candidate CSV](../../../data/prompts.csv) holds the original labels. [Blind AI input](../../../data/prompts_ai_blind.csv) shows only opaque keys and prompt text. [AI pass 1](../../../data/prompts_ai_pass_1.csv) and [AI pass 2](../../../data/prompts_ai_pass_2.csv) contain the two judgments. Wait until the independent review is complete before looking at these results.
- [V3 quality and disagreement report](../../../reports/dataset_quality_v3.json) joins the two passes to the original IDs, prompt fingerprints, provisionals, human verification state and diagnostics. [Adjudication notes](../../../data/prompts_ai_adjudication.json) give provisional recommendations for the seven AI disagreements and one proposed exclusion.
- [M04 learning guide](../M04.md) explains the code and why the dataset checks matter. The [change log](../../dataset_changelog.md) traces V1 through V3.

## Review your assigned sheet

1. Each member opens their assigned CSV and imports all columns as text. Read the rubric and independently review all rows in your sheet before seeing AI suggestions or the other member's judgments. Write a short reason based on what an adequate answer must do.
2. Leave `review_key` and `prompt` exactly as supplied. Use the same real team handle in `reviewer_id` on each of your rows. Use a different handle from your teammate.
3. Fill `decision`, `reviewed_tier` and `notes` using one of these combinations:
   - `verify` with `simple`, `medium` or `complex` and a reason. Example notes for an inventory lookup are “The folder count is explicitly provided.”
   - `discuss` with a blank tier and a specific concern. Example notes are “The proposed SQL rewrite is missing, so I cannot compare the queries.”
   - `exclude` with a blank tier and a reason. Example notes are “The query pair is missing and we cannot make a reproducible judgment.”
4. Save each member’s independent completed sheet separately before reconciliation. Compare the 12 shared rows by `review_key`. Record the number with two valid initial tier judgments, the number matching, the number differing and the number that could not be paired. Raw agreement is matches divided by paired tiers. A blank or excluded tier is outside that denominator. Keep a record of exclusions separately.
5. Discuss the shared rows with different decisions and any solo rows marked `discuss`. Use the short adequate answer test in the rubric. Open the V3 report at this point to see why the AI passes differed. Both members enter the same final decision and tier on the shared rows. If the task remains unsuitable, enter `exclude` with reasons. Keep unresolved entries as `discuss` until you reach a decision. Export will stop while any remain. Preserve the separate initial copies for traceability.

The representative sample has 46 prompts, spanning all 13 task categories, all three tiers and both contrast sets. An additional 29 priority prompts cover AI disagreement, ambiguity, missing context or low certainty. Longer simple and shorter complex prompts and recurring verbs are included. Sheet order and assignment are deterministic. Only the rows actually verified by people can receive the `human_verified` label.

## Validate and freeze after human review

Run from the project root in PowerShell. Use `.venv311` instead of `.venv` if that is the name of your local environment.

```powershell
$python = '.\.venv\Scripts\python.exe'
$sheets = @('--member-1', 'data/reconciliation/prompts_spot_check_member_1.csv',
            '--member-2', 'data/reconciliation/prompts_spot_check_member_2.csv')
& $python -m scripts.build_dataset validate
& $python -m scripts.annotate_dataset prepare @sheets
& $python -m pytest -q
```

`prepare` regenerates the report from the stored AI passes and preserves existing spot-check sheets. For separate reconciled copies, add `--member-1 <path>` and `--member-2 <path>` to the V3 commands.

The team authorized the current snapshot. To verify repeatability with the same reconciled sheets, use a fresh output path so the frozen CSV is preserved:

```powershell
$manifest = & $python -m scripts.annotate_dataset export-ai-assisted @sheets --authorize-ai-assisted --output data/prompts_training_ai_assisted_reproduction.csv
if ($LASTEXITCODE -eq 0) {
    $manifest | Set-Content -Encoding utf8 data/prompts_training_ai_assisted_reproduction_manifest.json
}
```

The export requires two different reviewer IDs and final decisions for every assigned row. It rejects stale prompt text, conflicting shared judgments and conflicts with existing full human review. It excludes rows explicitly excluded by humans and validates the remaining records. A new output filename is required. The CSV has a `label_provenance` column with `human_verified` or `ai_reviewed_only`. Save the manifest with the exact CSV and both completed sheets. The manifest records the version, SHA-256 values, counts and sheet fingerprints. The authorization flag records an explicit choice to export under the V3 policy. Team members confirm the actual identities and review work.

The strict route remains available via `scripts.build_dataset export-approved`. It reads `data/prompts_review.csv` and still requires a full human disposition on every row. The V2 full-review sheets `prompts_annotation_member_1.csv` and `prompts_annotation_member_2.csv` are preserved for that route.

## What the AI results mean

The two AI passes matched on 266 of 273 prompts (97.44%). On those 266, they kept 245 original suggestions and changed 21. They flagged 14 ambiguous prompts across the whole corpus. Seven tier disagreements need human resolution. P051 is a proposed exclusion because a SQL equivalence question lacks the queries or rewrite to compare.

A high match rate means the AI assessments applied similar judgments. They may share systematic mistakes. Qualitative certainty is a subjective description. Shortcut scores in the report are descriptive diagnostics. M05 should later keep template families together, use prompt content for classifier features, and keep the independent benchmark separate.
