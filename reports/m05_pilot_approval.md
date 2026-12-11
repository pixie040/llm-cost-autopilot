# M05-P final review and proposed approval package

## Blinded smoke grading

Reviewed the submitted grading_completed.csv read-only. SHA-256 7d8a22b6b314d7a3fac27dc50a66101e76795397f2fa1c6cae856c546e81bc8c. All required legacy columns exist. Four distinct anonymous IDs cover the two expected prompts twice each. Prompt text matches the smoke fixture exactly. All answers and notes are populated, and the sheet contains no model column or explicit model identification in its text. The original answer bytes cannot be compared with the inference export without additional evidence. No private mapping was consulted.

The score cells use spreadsheet whole-number decimals. The totals in sheet order are 6, 5, 4 and 6, averaging 5.25/6. Mean correctness is 2.00/2, completeness 1.75/2 and instruction-following 1.50/2. Critical errors marked No in all four rows.

- a87b2d64 and 4d6eb07c, clock, 6 each. Both give 4 hours 30 minutes. The question requires the duration. Both provisionally pass on content.
- 29c30f16, note, 5. It directly asks for Tuesday fern watering, but contains three sentences. It provisionally fails the essential two-sentence requirement despite its score.
- 2b6648b1, note, 4. It narrates the intention instead of addressing the neighbor and consists of one sentence. It provisionally fails on both total and essential compliance.

These are content checks against the teammate's notes, with no changes to the original grades. Under structured validation the legacy sheet records three UNVERIFIED and one FAIL, because the essential field is absent. The two provisional clock passes and the three-sentence note failure require human confirmation in the new field. This is an AI-assisted audit, not a second independent grading.

## Vivobook evidence pending

Available: grading_completed.csv. Missing for this run: vivobook-smoke.jsonl, vivobook-smoke.jsonl.manifest.json, the Vivobook export.json and the smoke resume verification output (before/after JSONL hashes or equivalent). Existing local export metadata belongs to mock runs. The sheet corroborates grading coverage only. Actual schedule identities, attempts and status, finish reasons, raw response fidelity, token rates, wall/server/loading durations, residency, Vivobook hardware, Ollama version/digests, effective payload parity, export fingerprint and no-duplicate resume all await coordinator verification.

A separate coordinator should compare the four original source records, manifest, input fixtures, original blinded export and export fingerprint, and return only aggregate counts and consistency outcomes. Keep source JSONL and any model-linked evidence away from blind reviewers. For resume, compare the same completed-run JSONL SHA-256 before and after normal resume. Keep grading copies separate from the source materials.

## Proposed official rubric, pending team approval

Score correctness, completeness and instruction-following from 0 to 2. Require Yes/No for critical_error and essential_requirements_met, plus explanatory notes. Before generation, agree on essential task checks for each prompt. Accept logically equivalent answers. PASS requires total at least 5, correctness 2, critical error No, essential requirements Yes and completed grading fields. A known disqualifier yields FAIL even if another field is blank. Otherwise missing judgments are UNVERIFIED. Blank values are never interpreted as No or Yes. Future exports include an empty essential_requirements_met column. Legacy sheets remain readable. The CLI checks format and applies recorded scores, flags and notes. It does not infer scores or judge answer content.

## Pilot prompt decisions

Existing detailed reference findings are in [pilot readiness](m05_pilot_readiness.md). All the following decisions remain pending human approval. Preserve the supplied CSV until a separate revised version is explicitly approved.

| Prompt ID | Concern | Proposed resolution | Revision needed | Grading impact | Approval |
|---|---|---|---|---|---|
| S03, S05, S06, S07, M01 | Broad sealed-topic flags | Compare task structure privately | Only if a close variant is confirmed | Keep format, expression-only, calculation, list-only and statistic/parameter requirements, respectively | Pending |
| S04 | Sealed-topic and possible arithmetic preflight overlap | Compare exact preflight and operations | Replace if related | If retained, require arithmetic and result | Pending |
| M02 | Sealed-topic flag and inventory accounting ambiguity | Review privately and clarify whether goods were consumed | Proposed clarification | Credit justified inventory qualifications and require both recognition timings | Pending |
| M05, M07, M10 | Possibly simple | Recheck tiers against rubric and preserve balance | Depends on review | Require corrected loop with rationale, 40%, and 25 excluding missing values, respectively | Pending |
| C07 | Possibly medium | Review the narrow SQL task | Depends on review | Require duplicate example with both row counts and explanation | Pending |
| C10 | Named proof may reward recall | Decide whether it tests intended reasoning | Depends on review | Require finite-list construction and omitted divisor contradiction | Pending |
| C08 | Local idempotency does not guarantee the external effect | Clarify provider idempotency or authoritative reconciliation before retry, with bounded retries and status reporting | Reference/rubric clarification proposed | Grade the uncertain external effect separately from local deduplication | Pending |
| All rows | Authorship unverified | Confirm authorship, assistance and reuse with contributor | Metadata revision depends on evidence | None | Pending |

## Leakage and preflight

Authorized M04 fingerprints matched the [readiness report](m05_pilot_readiness.md). The runner reverified 190/41/41 membership with split SHA-256 7f5ab661d9d5e4a07937a3f557cf48e999931be0b81733a17f3e4e20940664a5. No automatic flags across 30 × 41 exact/normalized text, ID, declared family and sequence-similarity comparisons. Broad human review flags above remain open. Automatic checks cannot establish semantic independence.

Exact preflight wording still pending for JSON-only active=true, arithmetic totaling ₹110, second-largest distinct Python value and the even-square parity proof. Verify all four original records and close variants against the pilot and sealed set. Report any confirmed prior exposure privately, without test text or labels. Summaries alone cannot establish exclusion or exposure.

## Team approval checklist and proposed go/no-go

- [ ] Final 30 prompts with provenance, verified references, task-specific essential requirements and final grading rubric.
- [ ] Four exact preflight exclusions and human semantic review of all leakage flags.
- [ ] Effective configuration, per-prompt budgets 256/512/1024 by tier, exact model tags and digests, laptop conditions and residency plan.
- [ ] Proposed criteria agreed before generation. Smaller model passes at least 7/10 simple. Stronger passes at least 21/30 overall and 5/10 complex. Stronger passes minus smaller passes across medium and complex is at least 3. At least 27/30 pairs have conclusive grades for both answers. Zero out-of-memory failures.
- [ ] Proposed efficiency criterion: on simple prompts with conclusive PASS and completed latest attempts for both models, divide the sum of smaller-model wall_ms by the sum of stronger-model wall_ms for the same prompts. Require ratio at most 0.80 over at least five pairs under the approved residency settings. Otherwise mark the efficiency result inconclusive if fewer than five pairs, or no-go if the ratio exceeds 0.80. Report pair count and residency alongside the ratio. This measures observed latency, without a cost claim.
- [ ] Both teammates explicitly approve on the actual experiment fingerprint. No human approval fields have been populated.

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
$pilotArgs = @('--mode','pilot','--input','data/m05_pilot_prompts_final.csv','--preflight','data/manual_preflight.csv','--config','benchmark_config.json','--output',$pilot)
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

Verification on the PR branch: 145 baseline tests passed. After the change, 31 focused benchmark and grading tests passed in 44.32 seconds, and all 158 regression tests passed in 56.42 seconds. The benchmark suite uses mock inference and covers the approval gate.
