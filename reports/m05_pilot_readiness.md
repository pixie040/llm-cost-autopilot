# M05-P proposed pilot readiness

**Engineering integration passes. Experiment approval is pending.** Base main b133c34 includes the merged runner and Early M08. The repository and Downloads submissions both arrived as m05_pilot_prompts_final.csv.csv. Only the destination filename changed. A path-specific Git attribute preserves the original bytes across platforms.

## Input and configuration

- Pilot CSV SHA-256: 923fbf1e1688c3d8c6f215133ed5110f2a6d96aa6d2e9901efb9cac683b4b5e6.
- The runner parsed 30 UTF-8 CSV records, 30 unique IDs, 30 distinct nonblank prompts after Unicode/case/whitespace normalization, and 30 distinct descriptive snake_case groups. All references are nonempty. S03 has an intentional embedded line break. Distinct group strings alone do not prove independent reasoning tasks.
- The ten simple records each specify 256 output tokens, the ten medium records 512, and the ten complex records 1024. Counts describe supplied labels. All source fields say human_authored_pilot. File delivery establishes custody only. Ask the contributor to confirm authorship, assistance and reuse before treating this as verified provenance.
- Effective config SHA-256: ee524065b6c9c17aeeac403b919f82dd5d5c9bbc3807a9afed25cc13c3eef584. Temperature 0, seed 42, context 2048, CPU, stream false, keep_alive 0, timeout 180 seconds, common system instruction “Answer the user's request.”
- Captured payloads in memory before HTTP dispatch for every row and both tags. All 30 pairs matched after removing only the model field. Each carried the original prompt and its exact budget. Only the prompt and common system instruction were language inputs. No pilot answers were generated.
- The runner builds the final approval fingerprint using the file hash, model identities and available digests, configuration, server version, mode, ordered IDs and leakage inputs. A final experiment fingerprint cannot be issued here without the actual preflight and required inventory.

## Reference and rubric review

Accept logically equivalent solutions. Grade explicit output formatting separately from correctness. Apply a shared rubric before seeing model identities. The notes below are proposals for human review; every submitted reference and label is preserved.

| IDs | Review finding |
|---|---|
| S01–S03 | S01 correctly requires both conditions. S02 specifies uppercase text only. S03 requires both invoice fields, correct values, and two lines. |
| S04 | 4 × 6 + 7 = 31. The two-step arithmetic structure may match a manual preflight variant. Compare the operations and story structure before inclusion. |
| S05–S07 | len(items), 150 minutes, and [1, 2, 5, 7] meet the respective tasks. Treat S05 reference backticks as formatting. |
| S08–S10 | Xylem and its transport function are sufficient. The sale price is ₹720. Accept equivalent standard SQL predicates returning the requested names. |
| M01–M02 | The 42 cm sample mean estimates the greenhouse population mean. M02 intends July cash/June accrual. Receipt of inventory can create an asset rather than an immediate expense. Clarify the consumption assumption or credit a justified inventory qualification. |
| M03–M04 | Check first occurrence in original order, case, spaces and three tests including empty input. For SQL, verify every customer survives and zero orders count as zero. An equivalent correlated aggregate can pass. |
| M05 | The exclusive stop explains the missing 5. Correcting one boundary is plausibly simple. |
| M06–M07 | M06 totals 40; cumulative shares are 45%, 75%, 95%, 100%, requiring three categories. M07 asks for 2/5 = 40% with one count and division; plausibly simple. |
| M08–M10 | M08 must reject a premature close and unmatched opens, ignore other characters and support empty input. M09 gives 7.2 versus 0.72 hours, 6.48 hours avoided for ₹200. Either recommendation can earn credit with justification. M10 gives 25 from four observed values and is plausibly simple. |
| C01–C02 | The critical path A–B–D–F takes 12 days versus 10. C02 requires an exact median, correct expiration, duplicates, warm-up and even windows. Accept ordered structures or simpler exact algorithms with honest complexity; the prompt sets no mandatory update-time target. |
| C03–C04 | The two C03 witness distributions sum to one, recover all three marginals, and attain 0.35 and 0.85. Require both proof and attainability. C04 pooled rates are 19/110 and 80/110; explain the different case mixes. |
| C05–C06 | Merge all duplicates with at most K live heads. Allow O(K + T log(max(2,K))) including scanning empty streams. C06 allows multiple architectures if isolation, tenant restore, de-identification, migration and a three-person operations team are addressed. |
| C07 | One duplicated row suffices to show two results versus one. This is a narrow SQL concept and may fit medium. |
| C08 | Local unique keys and stored results deduplicate local requests. A crash after a provider charge and before local commit leaves an external effect uncertain. Require provider-side stable idempotency or authoritative reconciliation before reissuing a charge. If the provider supports neither, retain pending/manual review and avoid promising exactly-once charging. Also check payload conflicts, bounded transient retries, backoff and status delivery. |
| C09–C10 | C09 needs deterministic dialect/locale/schema handling, validation, commit policy, idempotency and compatibility. C10 must use the product of all listed primes plus one and establish a new prime divisor; the constructed number can be composite. A rehearsed named proof may probe recall as much as reasoning. Review the complex label. |

## Leakage and outstanding decisions

Verified the authorized M04 CSV (a2f3b5235f86722da88a036735cdc44485deef0a28a4b0292a1c87bbd660e982), manifest bytes (8ed2f223d9b64366beb3b60fdd2a290be3f749d5634ecef53751425fbeaf25db), and ordered record fingerprint (95fa8d9c5a6830e0a4d2aec5d557a910851d2b532859993f2cf130f783a52f7a). Existing split verification passed at 190 train, 41 validation and 41 sealed test records, membership SHA-256 7f5ab661d9d5e4a07937a3f557cf48e999931be0b81733a17f3e4e20940664a5.

Across 1,230 pilot/sealed comparisons the runner returned zero ID, exact/normalized text, declared family or sequence-similarity flags (threshold 0.82). A separate topic-keyword screen flagged S03, S04, S05, S06, S07, M01 and M02 for human semantic review. These are broad topic signals. Neither screen establishes paraphrase independence. Review task structure and family assignments privately; keep sealed text and labels out of the grading materials.

The exact four-record manual preflight manifest was not found. Exclusion of those prompts and close variants remains pending, especially S04. Both teammates must resolve these findings and approve the final prompt list, preflight exclusions, leakage checks, rubric including equivalent answers, exact generation settings and go/no-go criteria. Any approved input edit requires fresh validation and a new experiment fingerprint.

## Execution evidence and teammate commands

17 benchmark tests passed in 9.57 seconds. The complete suite passed 144 tests in 13.84 seconds. Two separate development smoke prompts produced four mocked records and zero new generation requests on resume. Seed-42 randomized export produced four anonymous grading rows with blank scores. The private model mapping was separate and git check-ignore confirmed exclusion.

Local Ollama listed qwen2.5:0.5b, qwen2.5:1.5b and gemma3:270m. Both exact instruct tags were absent, so real smoke is pending. On the teammate machine, use the pinned environment from the README. Run the smoke commands only after inventory shows both exact tags.

~~~powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m pytest -q tests/test_benchmark_runner.py
& $py -m pytest -q
(Invoke-RestMethod http://localhost:11434/api/tags).models | Select-Object name,digest
& $py -m scripts.run_benchmark --input data/benchmark_smoke.csv --config benchmark_config.json --output reports/benchmark_runs/team-smoke.jsonl
& $py -m scripts.run_benchmark --input data/benchmark_smoke.csv --config benchmark_config.json --output reports/benchmark_runs/team-smoke.jsonl --resume
& $py -m scripts.export_benchmark --input reports/benchmark_runs/team-smoke.jsonl --directory reports/benchmark_runs/team-grading --seed 42
~~~

Share only grading.csv with graders. Once the four exact preflight rows are available in runner CSV format, place them at the path below. This review command omits the approval file and stops before generation. If checks pass up to the approval gate, use the printed experiment fingerprint for both reviewers' decision.

~~~powershell
& $py -m scripts.run_benchmark --mode pilot --input data/m05_pilot_prompts_final.csv --preflight data/manual_preflight.csv --config benchmark_config.json --output reports/benchmark_runs/team-pilot.jsonl
~~~

## Verify the execution laptop and run a real smoke

Run these commands from the checked-out PR revision on the Vivobook. The manifest obtains machine information there at runtime. The installed RAM figure sums the physical memory modules reported by Windows. Available system RAM is a separate start-of-run sample. GPU names identify reported video controllers; the benchmark requests CPU execution. A blocked CIM provider, missing detail or unavailable Git checkout can leave fields null. Compare the OS inventory and Ollama tag details before the smoke.

~~~powershell
$py = '.\.venv\Scripts\python.exe'
& $py --version
git rev-parse HEAD
Get-CimInstance Win32_ComputerSystem | Select-Object Manufacturer,Model,NumberOfLogicalProcessors
Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version,FreePhysicalMemory
Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors
Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity
Get-CimInstance Win32_VideoController | Select-Object Name
$api = 'http://localhost:11434/api'
(Invoke-RestMethod "$api/version").version
$inventory = (Invoke-RestMethod "$api/tags").models
$inventory | Select-Object name,digest,@{n='quantization';e={$_.details.quantization_level}}
foreach ($tag in 'qwen2.5:1.5b-instruct','qwen2.5:3b-instruct') {
    if ($tag -cnotin $inventory.name) { throw "Missing exact tag $tag" }
}
$out = "reports/benchmark_runs/vivobook-smoke-$(Get-Date -Format yyyyMMdd-HHmmss).jsonl"
& $py -m scripts.run_benchmark --mode smoke --config benchmark_config.json --input data/benchmark_smoke.csv --output $out
if ($LASTEXITCODE) { throw 'Smoke command failed' }
$m = Get-Content "$out.manifest.json" -Raw | ConvertFrom-Json
$m | ConvertTo-Json -Depth 12
Get-Content $out | ForEach-Object { $_ | ConvertFrom-Json } | Select-Object prompt_id,model,status,residency_at_start,wall_ms
~~~

Verify four attempt outcomes. A finished schedule can contain failures or truncations. hardware.before_execution records the initial /api/ps observation, while the JSONL holds the observations immediately around each request. execution_order is the planned model-major sequence; JSONL order records actual attempts and retries. Resumes append fresh host snapshots while retaining the original. Git HEAD identifies the checkout commit; it cannot identify uncommitted edits. Model quantization comes from the exact inventory entry when Ollama supplies it. The smoke command uses the two development prompts.

See the [final blinded smoke review and proposed approval package](m05_pilot_approval.md) for grading validation, unresolved decisions and current execution instructions.
