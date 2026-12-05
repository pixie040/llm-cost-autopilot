# Prompt complexity labeling, rubric 2.0

Read the prompt and imagine what a satisfactory answer must do. Judge the reasoning, ambiguity, constraints and task depth. Keep model performance as a separate measurement.

## What the label means

Intrinsic complexity estimates the effort to give a satisfactory answer. Look for dependent steps, abstraction, domain knowledge, interacting constraints, algorithmic difficulty, synthesis, ambiguity resolution and the required standard of correctness. Prompt length, reading difficulty and requested output length describe the presentation. Answerability depends on whether the necessary inputs are present or reasonably inferable. Model capability depends on measured outputs, and a routing decision depends on quality, time and resource trade-offs. A direct lookup may need a missing source. A small model can sometimes answer a demanding question correctly. Neither event changes the intrinsic target.

## Tiers

- **Simple** covers direct recall, one basic calculation, straightforward lookup or a literal transformation. Examples include expanding CPU, multiplying 15 by 8 and converting text to uppercase.
- **Medium** covers explanations, comparisons, small programs or several related steps. Examples include explaining binary search with an example, comparing CSV and JSON for nested data and preserving order while removing duplicates in Python.
- **Complex** covers substantial reasoning, advanced debugging, synthesis or interacting constraints. Examples include reconciling records across concurrent retries and proving the minimum number of weighings in a puzzle.

Length is a weak proxy for what a reader must do. A paragraph that asks only for the count of folders in an inventory is simple. “Merge k lazy sorted iterators stably in O(k) extra space.” is complex. A programming prompt can ask for a literal, a standalone function or a constrained algorithm. Give ambiguity weight only when resolving it is a substantial part of the requested task. A straightforward clarification can be simple. A long list of independent, mechanical changes may stay simple or medium. Two interacting conditions can justify a complex label when they create important cases or trade-offs.

## Review decision procedure

1. Describe the requested deliverable in your own words. Identify the information supplied and what would be needed to answer. “What is today's value in our private inventory?” requests a direct lookup with unavailable information. Record the gap and ask for the inventory extract or exclude the example.
2. Sketch the shortest satisfactory approach. A single direct operation or a list of independent direct operations usually qualifies as simple. The verb “compare” can mean just selecting the larger integer. Technical terms can appear in a direct lookup.
3. Use medium when several familiar steps depend on one another or the answer requires an explanation, ordinary debugging or a comparison with meaningful criteria. Calculating a discounted price followed by tax requires the discount result for the tax calculation. Calculating three independent discounts can still be simple.
4. Use complex when familiar steps are insufficient by themselves because cases interact, the reasoning is nontrivial, or a robust solution must reconcile constraints. Comparing two replicas under ordinary read/write semantics can be medium. Explaining which guarantees remain during a partition while preventing duplicate bookings requires reasoning across components and failures.
5. If multiple interpretations produce different tiers, record them and use `needs_discussion`. A stable, explicitly stated assumption can support an assigned tier if alternatives would lead to similar reasoning. If requested content is missing and the intended deliverable can be clarified, revise the prompt under a new fingerprint and re-review it. If the task is inherently unanswerable, requires unavailable private information, or remains unresolved after discussion, mark it `excluded` with a reason. Record uncertainty even when retaining an example.

The rubric is a structured judgment aid. It has no fitted weights or validated thresholds.

## CSV contract

- `id` is a unique, nonblank stable identifier.
- `prompt` is the original text, with whitespace and formatting preserved, containing at least one non-whitespace character and at most 8,000 Python characters.
- `task` describes the main deliverable. Use `factual_qa` for fact retrieval, `definition` for meaning, `math` for calculations or mathematical proof, `logic` for deductions and constraints, `programming` for creating code and `debugging` for diagnosing existing behavior.
- Use `summarization` for condensing information, `transformation` for changing form or tone, `comparison` for contrasting alternatives, `data_analysis` for interpreting supplied or described data, `system_design` for defining components and their behavior, `structured_output` for explicit machine-readable or tabular formats and `problem_solving` for practical decisions. When categories overlap, prefer the main requested deliverable.
- `tier` is `simple`, `medium` or `complex`.
- `source` records actual origin. All checked-in candidates use `synthetic` because they were authored for this dataset. Record a specific source or source family if future prompts are adapted from external material.
- `template_group` identifies a shared source template or prompt family. Give paraphrases, repeated skeletons and parameter variants the same group. Multi-record families and their rationales are in `data/template_families.json`. Human reviewers should check remaining singleton groups and any cross-group similarity signals before a split.

## Two-person review

1. Both reviewers read rubric 2.0. Each makes a private copy of `data/prompts_calibration.csv`, opens the CSV with all columns imported as text, and independently fills the 26 `calibration` rows before opening the suggested labels. Fill `reviewer_id`, `assigned_tier` and `notes`. Use notes for missing context and template concerns. If a tier cannot be determined, leave it blank and explain why.
2. Keep the independent copies. Join them by ID and compare the assigned tiers before discussing. Raw agreement is the count of identical tiers divided by the count of rows with two valid tiers. Report that denominator and the count of blank or disputed rows. Cohen's kappa can optionally adjust for agreement expected from each reviewer's tier frequency. Small, deliberately selected samples make it unstable. Agreement alone cannot establish correctness.
3. Review the 13 `double_review` rows independently using the same blind sheet. These cover every task and all three suggested tiers. Divide remaining IDs by the P137 boundary and transfer only reconciled decisions to `data/prompts_review.csv`. Leave the six candidate fields and `suggested_tier` intact. Record a matching decision as `approved`, or a different tier as `changed` with a reason. Both require the reviewed tier and a real team identifier.
4. Use `needs_discussion` for unresolved rows or `excluded` for unsuitable rows. Both need notes and reviewer ID with an empty reviewed tier. Document the agreed answer outline, concerns, and revised tier where applicable. Preserve untouched `unreviewed` rows with blank review fields. Keep separate copies of decisions when revising candidate text and re-review any row whose candidate fields change. Import checks flag stale content and the builder preserves existing review files.
5. Run `validate`, inspect `review.status_counts`, `review.effective_tier_counts`, task mix and template families. Effective counts use suggestions provisionally for pending rows and omit exclusions. Export only after all remaining decisions are resolved, then save the export's version and fingerprints with the annotations. The export verifies decision consistency. The team verifies who annotated, calibration and semantic grouping.
6. Keep the independent benchmark outside classifier development and away from annotation, examples and tuning. Use `validate --evaluation <path>` when it exists to check IDs, normalized prompts and template groups. Inspect semantic overlap separately. M05 should group related templates and source families across its future partitions and keep final test labels outside tuning.

## Collect natural prompts

Each team member should contribute 15–30 prompts they actually wrote, aiming for 30–60 total. Include realistic everyday, work, study and programming requests, and preserve natural wording, including some underspecified examples for adjudication. Keep submissions in a separate intake file until privacy and source checks pass. Use a stable nonidentifying source family and document permission. Exclude passwords, credentials, private conversations, confidential code and personal information. Synthetic examples keep their synthetic provenance. Include public examples only after reviewing their license and attribution terms.
