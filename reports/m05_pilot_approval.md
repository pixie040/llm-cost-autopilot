# M05-P consolidated pilot approval package

**Team approval pending.** Review [candidate v2](../data/m05_pilot_prompts_candidate_v2.csv) against the [original teammate submission](../data/m05_pilot_prompts_final.csv). The original is byte-identical at SHA-256 923fbf1e1688c3d8c6f215133ed5110f2a6d96aa6d2e9901efb9cac683b4b5e6. Candidate v2 is separately versioned at 7d4234231d3e31f1e5ac458b5eb77e7d6df67b7277b05ae7ef008d10e596444a and has no approval. The expected_answer and essential_requirements columns give task-specific grading criteria for each of the 30 prompts. The existing runner sends only prompt and common system text, plus generation options. Candidate text ranges from 83 to 475 characters. It retains 10 prompts per tier, exact budgets of 256/512/1024, distinct IDs and template groups, and a mix of language, domain knowledge, quantitative reasoning, coding and design.

## Original-to-candidate review

- S03 invoice extraction becomes compass expansion. S04 arithmetic becomes sign interpretation. S05 Python length becomes musical rest. S06 time conversion becomes punctuation recall. S07 list sorting becomes accessibility example. These substitutions retire the previously flagged reasoning patterns on development-side evidence. They do not establish categorical semantic independence from the sealed set.
- S09 discount arithmetic becomes BCC visibility. S10 filtering active rows becomes draft status interpretation. These retire additional surface similarities to the known arithmetic and active=true preflight summaries.
- M01 sample statistic becomes coverage bias, remedy and explanation. M02 retains the intended accounting distinction, using an explicitly consumed cleaning service and removing inventory ambiguity. M02 still belongs to accounting recognition and merits controlled review if the reviewers have evidence of a related task.
- M05 single off-by-one repair becomes mutation-during-iteration diagnosis with order and identity constraints. M07 one counting operation becomes incident reconstruction with duplicate events and open state. M10 a single mean becomes observed comparison, missingness bias and corroboration.
- C07 duplicate demonstration becomes per-key multiset aggregation with general algorithm, rationale and boundary case. C08 distinguishes local persistence from external provider effects and requires safety when provider reconciliation is unavailable. C10 familiar proof becomes a constrained assignment with uniqueness, general matching and an impossibility certificate.
- C01 reference clarifies the parallel branch slack. C05 includes initialization and the one-stream/empty-stream complexity boundary. Remaining prompt/reference text was retained after review, with explicit essentials added for every row. Correct alternative algorithms with honestly stated complexity are eligible when they satisfy the prompt. The median prompt, for example, does not mandate logarithmic updates.
- Every row records whether its content is retained from the teammate submission, AI-revised, or retains the prompt with an AI-revised reference. The original authorship claim remains unverified. Complexity judgments are rubric proposals pending approval, with no reweighting from model outcomes.

## AI-assisted blinded smoke review

Independent content assessment by AI, recorded separately from the human CSV. The original grading_completed.csv was read-only, SHA-256 7d8a22b6b314d7a3fac27dc50a66101e76795397f2fa1c6cae856c546e81bc8c. Four unique anonymous IDs cover two prompts twice each. Prompt text matches the smoke input. Notes and answer text are present. No mapping was accessed. Scores below are correctness/completeness/instruction-following.

- a87b2d64cacb4e9882105b5d34c2c029: 2/2/2, critical No, essentials Yes, provisional PASS. Computes the requested four hours and thirty minutes, gives the complete duration and follows the open answer format. No score difference.
- 29c30f16e4a54172b0c92fcb271df3e0: 2/2/1, critical No, essentials No, provisional FAIL. Correct action, recipient and Tuesday, and a complete direct note. Three sentences violate the exact two-sentence instruction. No score difference.
- 2b6648b15ed249efb8a54e68c76c514a: 2/1/1, critical No, essentials No, provisional FAIL. Fern watering on Tuesday is factually aligned. It describes asking instead of providing a direct note, and only one sentence is present. No score difference.
- 4d6eb07c358f44f09e27def04a5d0c79: 2/2/2, critical No, essentials Yes, provisional PASS. Directly states the complete correct duration. No score difference.

All essential judgments above are AI-assisted additions. The human sheet left that field absent. Its validator outcomes remain three UNVERIFIED and one FAIL.

## Proposed final rubric

- Correctness 0: wrong core answer or untenable method. 1: partly valid with a material factual, calculation or reasoning defect. 2: correct core answer and reasoning for the task.
- Completeness 0: most requested substance missing. 1: meaningful partial response with an omission. 2: all requested substantive components present.
- Instruction-following 0: disregards the requested deliverable or major constraints. 1: fulfills the main request with a material instruction deviation. 2: follows all explicit constraints.
- Critical error Yes covers a materially harmful recommendation, fabricated decisive evidence, or a defect that would invalidate real use of the answer (for example blindly reissuing an uncertain charge). Record the exact defect. Minor formatting alone is not a critical error.
- Essential requirements are the candidate CSV criteria, including explicitly mandatory output form. Cosmetic formatting has no penalty. Penalize strict format violations under instruction-following and mark essentials No where the prompt made the format mandatory. Accept logically equivalent answers or robust alternative implementations.
- PASS requires at least 5/6, correctness 2, no critical error and all essentials met, with notes and completed fields. A known disqualifier is FAIL. Otherwise missing evidence is UNVERIFIED. Grade assessable truncated/unknown-text answers as received and retain the status. Missing or unusable answers from infrastructure failures are UNVERIFIED, count as no pass on fixed denominators, and make their pair inconclusive.
- Two reviewers score independently on the blinded sheet. Compare by anonymous ID, preserve both originals, reconcile disagreements by citing the rubric and specific evidence, document the adjudication, and leave unresolved outcomes UNVERIFIED. Reveal model identities only after consensus grades are locked.

## Leakage, artifacts and preflight

The original, candidate and frozen artifacts were checked using the repository loader. Frozen CSV SHA-256 a2f3b5235f86722da88a036735cdc44485deef0a28a4b0292a1c87bbd660e982. Manifest SHA-256 8ed2f223d9b64366beb3b60fdd2a290be3f749d5634ecef53751425fbeaf25db. The runner verified 190/41/41 membership at split SHA-256 7f5ab661d9d5e4a07937a3f557cf48e999931be0b81733a17f3e4e20940664a5. Zero candidate ID, exact/normalized, declared group or sequence flags across 1,230 comparisons. Declared grouping and lexical similarity cannot establish paraphrase independence. Development-side comparison retires six flagged task patterns via replacement, with revised M02 still flagged for controlled accounting-family review. New candidate labels and references were not developed from sealed contents.

The project docs and reports contain summaries only for the exact four manual prompts sought: JSON-only active=true, arithmetic totaling Rs 110, second-largest distinct Python value and the even-square parity proof. No exact manifest found. Once supplied, preserve its exact text and groups; run the approval precheck below to compare pilot against both pools. A coordinator should also run the same sealed check with the four preflight rows as input and no preflight pool, then inspect family/paraphrase relations privately. Return only aggregate results and candidate IDs, never sealed text or labels.

The completed grading sheet was the only Vivobook artifact found. The coordinator still needs the original vivobook-smoke.jsonl, its .manifest.json, associated export.json and resume evidence (before/after JSONL hashes). Privately verify the source hash, four prompt/model combinations, prompt/response fidelity, completion and performance observations, environment, identity and payload parity. Report only blinded-safe aggregate results. Do not send a private mapping to graders.

## Proposed go/no-go and remaining human decisions

- Smaller model at least 7/10 simple passes. Stronger at least 21/30 overall and 5/10 complex. Stronger minus smaller passes across the same 20 medium/complex slots at least 3. At least 27/30 pairs have two conclusive PASS/FAIL grades. Zero OOM attempts including retries under approved conditions. Keep fixed denominators.
- Latency: among simple rows, include latest attempts only when both are conclusive PASS, status completed, positive finite client wall_ms, and both observed the same known residency_at_start state (both resident or both not_resident), under the same approved host, Ollama build, settings and keep-alive. Exclude missing or unmatched data and report counts by reason and residency. Require at least five eligible pairs. Divide the sum of smaller wall_ms by the sum of stronger wall_ms on those exact pairs. Ratio at most 0.80 passes; above 0.80 fails; fewer than five is inconclusive. This is measured latency under matched conditions. Do not tune the cutoff after results.
- Both teammates must review candidate v2, provenance, exact exclusions, controlled leakage findings, reference essentials, rubric, digests, effective configuration, host and residency plan, and all cutoffs. Record both decisions on the Vivobook experiment fingerprint before generation. No approval was recorded here.

## Verification record

All 31 focused and 158 regression tests passed. Captured 30 paired candidate payloads before HTTP dispatch: each pair matched except for the model tag, with exact row budgets and no references or essential requirements sent. Effective config hash ee524065b6c9c17aeeac403b919f82dd5d5c9bbc3807a9afed25cc13c3eef584. The proposed run uses qwen2.5:1.5b-instruct followed by qwen2.5:3b-instruct, temperature 0, seed 42, context 2048, CPU execution, disabled streaming, keep_alive 0, timeout 180 seconds and the shared system instruction from benchmark_config.json.

## Verified CLI handoff

Run from the repository root on Windows with the pinned environment and both required exact tags installed. Smoke commands are safe now. Use a fresh smoke output path and compare its SHA-256 across resume on the finished schedule.

~~~powershell
$py = '.\.venv\Scripts\python.exe'
$smoke = 'reports/benchmark_runs/vivobook-smoke-repeat.jsonl'
& $py -m scripts.run_benchmark --mode smoke --input data/benchmark_smoke.csv --config benchmark_config.json --output $smoke
if ($LASTEXITCODE) { throw 'Smoke failed' }
$before = (Get-FileHash $smoke).Hash
& $py -m scripts.run_benchmark --mode smoke --input data/benchmark_smoke.csv --config benchmark_config.json --output $smoke --resume
if ($LASTEXITCODE -or (Get-FileHash $smoke).Hash -ne $before) { throw 'Smoke resume verification failed' }
& $py -m scripts.export_benchmark --input $smoke --directory reports/benchmark_runs/vivobook-smoke-repeat-grading --seed 42
& $py -m scripts.validate_grading --input "$HOME/Downloads/grading_completed.csv"
~~~

After exact preflight arrives, run the precheck. A printed experiment SHA256 and pending-approval message are expected, without inference. Resolve any leakage flags first. Follow the [runner guide](../docs/modules/M05-P.md) to record two reviewer IDs and their decisions against the exact fingerprint.

~~~powershell
$pilot = 'reports/benchmark_runs/official-pilot.jsonl'
$pilotArgs = @('--mode','pilot','--input','data/m05_pilot_prompts_candidate_v2.csv','--preflight','data/manual_preflight.csv','--config','benchmark_config.json','--output',$pilot)
& $py -m scripts.run_benchmark @pilotArgs
~~~

**Only after team approval** run the first command. Use subsequent commands separately as needed. The retry command needs explicit authorization for infrastructure retries and may repeat an attempt with unknown upstream outcome. Preserve JSONL, manifest, pending marker and the original approval bytes.

~~~powershell
$approval = 'reports/benchmark_runs/official-approval.json'
& $py -m scripts.run_benchmark @pilotArgs --approval $approval
# Resume after interruption:
& $py -m scripts.run_benchmark @pilotArgs --approval $approval --resume
# Explicit infrastructure retries only:
& $py -m scripts.run_benchmark @pilotArgs --approval $approval --resume --retry
# After the schedule finishes:
& $py -m scripts.export_benchmark --input $pilot --directory reports/benchmark_runs/official-grading --seed 42
~~~

Give each reviewer a copy of grading.csv only. Keep the private mapping with the coordinator.
