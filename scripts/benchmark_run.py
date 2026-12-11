"""Verified inputs, experiment identity, locked append-only attempt history."""
import hashlib
import json
import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

import httpx

from app.classifier.splitting import load_verified_snapshot, read_object, verify_split
from app.llm import InferenceError, ModelUnavailable
from scripts.benchmark_core import Config, fingerprint, generate, normalized, prompts
from scripts.smoke_ollama import request_json

ROOT = Path(__file__).resolve().parents[1]
SPLIT = "7f5ab661d9d5e4a07937a3f557cf48e999931be0b81733a17f3e4e20940664a5"
RETRYABLE = {"timeout","connection_failure","http_error","insufficient_memory","missing_model","interrupted"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path: Path, value: dict) -> None:
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    with tmp.open("x", encoding="utf8") as file:
        json.dump(value, file, indent=2)
        file.flush()
        os.fsync(file.fileno())
    tmp.replace(path)


@contextmanager
def locked(output: Path):
    """OS releases the lock even on process death. Keep the inode for future opens."""
    output.parent.mkdir(parents=True, exist_ok=True)
    with Path(str(output)+".lock").open("a+b") as file:
        file.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def read_history(path: Path, repair: bool = False) -> list[dict]:
    data = path.read_bytes()
    if data and not data.endswith(b"\n"):
        if not repair:
            raise ValueError("Unterminated JSONL tail")
        start = data.rfind(b"\n")+1
        tail = data[start:]
        try:
            json.loads(tail)
        except (ValueError, UnicodeError):
            # Preserve torn bytes before removing the incomplete append.
            with path.with_suffix("."+uuid.uuid4().hex+".partial").open("xb") as backup:
                backup.write(tail)
                backup.flush()
                os.fsync(backup.fileno())
            with path.open("r+b") as file:
                file.truncate(start)
            data = data[:start]
        else:
            with path.open("ab") as file:
                file.write(b"\n")
    return [json.loads(line) for line in data.splitlines()]


def leakage(rows: list[dict], preflight: Path | None) -> dict:
    examples, _ = load_verified_snapshot(ROOT/"data/prompts_training_ai_assisted.csv",
                                        ROOT/"data/prompts_training_ai_assisted_manifest.json")
    split = read_object(ROOT/"reports/classifier_split.json")
    if split["split_sha256"] != SPLIT:
        raise ValueError("Unrecognized sealed split")
    reserved = [dict(id=e.record.id, prompt=e.record.prompt, template_group=e.record.template_group)
                for e in verify_split(split, examples)["test"]]
    pools = {"sealed":reserved}
    if preflight:
        prior = prompts(preflight,Config())
        if len(prior) != 4:
            raise ValueError("Expected four distinct preflight records")
        pools["preflight"] = [r | {"id":r["prompt_id"]} for r in prior]
    flags = []
    for row in rows:
        for source, pool in pools.items():
            for r in pool:
                a, b = normalized(row["prompt"]), normalized(r["prompt"])
                group = normalized(row.get("template_group",""))
                candidate_ids = {row["prompt_id"], row.get("original_dataset_id")} - {None, ""}
                reserved_ids = {r["id"], r.get("original_dataset_id")} - {None, ""}
                if candidate_ids & reserved_ids or a == b or (
                       group and group == normalized(r.get("template_group",""))):
                    kind = "overlap"
                elif SequenceMatcher(None,a,b,autojunk=False).ratio() >= 0.82:
                    kind = "review_similarity"
                else:
                    continue
                flag = dict(prompt_id=row["prompt_id"],source=source,kind=kind)
                if flag not in flags:
                    flags.append(flag)
    return dict(split_sha256=SPLIT,preflight_sha256=sha(preflight) if preflight else None,flags=flags)


def run(client: httpx.Client, path: Path, output: Path, cfg: Config, *, mode: str = "smoke",
        limit: int | None = None, resume: bool = False, retry: bool = False,
        preflight: Path | None = None, approval: Path | None = None) -> dict:
    from scripts.benchmark_hardware import hardware_snapshot, observation, schedule
    rows = prompts(path,cfg)
    if mode not in {"smoke","pilot","hardware"} or (retry and not resume):
        raise ValueError("Invalid mode or retry without resume")
    if limit is not None and (limit < 1 or mode == "pilot"):
        raise ValueError("Invalid prompt limit")
    if mode != "pilot" and len(rows) > 4:
        raise ValueError("Smoke and hardware runs allow at most four prompts")
    rows = rows[:limit]
    guard = leakage(rows,preflight)
    if guard["flags"]:
        raise ValueError("Input requires review: "+json.dumps(guard["flags"]))
    models = request_json(client,"GET","/api/tags").get("models")
    if not isinstance(models,list) or any(not isinstance(m,dict) or not isinstance(m.get("name"),str) for m in models):
        raise ValueError("Invalid Ollama inventory")
    tags = {m["name"]:m.get("digest") for m in models}
    missing = [m for m in cfg.models if m not in tags]
    if missing:
        raise ModelUnavailable("Missing required model tags: "+", ".join(missing))
    try:
        version = request_json(client,"GET","/api/version").get("version")
    except InferenceError:
        version = None
    quantization = {}
    for item in models:
        if item["name"] in cfg.models:
            details = item.get("details")
            level = details.get("quantization_level") if isinstance(details, dict) else None
            quantization[item["name"]] = level if isinstance(level, str) and level.strip() else None
    identity = dict(version=cfg.version,input_sha256=sha(path),prompt_ids=[r["prompt_id"] for r in rows],
                    config=cfg.model_dump(),config_sha256=fingerprint(cfg.model_dump()),mode=mode,
                    models={m:tags[m] for m in cfg.models},ollama_version=version, leakage=guard)
    if mode == "pilot":
        if not preflight:
            raise ValueError("Pilot overlap verification incomplete: four-record preflight CSV required")
        if not approval:
            raise ValueError("Team approval pending. Experiment SHA256 "+fingerprint(identity))
        decision = read_object(approval)
        reviewers = decision.get("reviewers",[])
        if (not isinstance(reviewers,list) or len(reviewers)!=2 or
            any(not isinstance(s,str) or not s.strip() for s in reviewers) or
            len({normalized(s) for s in reviewers})!=2 or decision.get("experiment_sha256")!=fingerprint(identity)
            or not all(decision.get(k) is True for k in
                       ("prompt_list","preflight","leakage","rubric","generation","go_no_go"))):
            raise ValueError("Team approval incomplete or mismatched. Experiment SHA256 "+fingerprint(identity))
        identity["approval_sha256"] = sha(approval)
    plan = schedule(rows,cfg,mode)
    manifest_path = Path(str(output)+".manifest.json")
    with locked(output):
        if resume:
            manifest = read_object(manifest_path)
            if manifest["experiment"] != identity:
                raise ValueError("Incompatible resume")
            history = read_history(output,repair=True)
        else:
            if output.exists() or manifest_path.exists():
                raise FileExistsError("Existing experiment. Use --resume or a new location.")
            manifest = dict(run_id=uuid.uuid4().hex,experiment=identity,started=now(),
                            hardware=hardware_snapshot(client, ROOT),
                            model_quantization=quantization, stream=False, num_gpu=0,
                            output_budgets={r["prompt_id"]:r["max_output_tokens"] for r in rows},
                            execution_order=[[phase,m,r["prompt_id"]] for phase,m,r in plan],
                            result_path=str(output.resolve()),status="running")
            output.touch(exist_ok=False)
            save(manifest_path,manifest)
            history = []
        latest = {}
        keys = {(p,m,r["prompt_id"]):fingerprint([r["prompt"],m,tags[m],identity]) for p,m,r in plan}
        for record in history:
            key = (record["phase"],record["model"],record["prompt_id"])
            if (record["run_id"] != manifest["run_id"] or record["identity"] != keys.get(key)
                or record["attempt"] != latest.get(key,{}).get("attempt",0)+1):
                raise ValueError("Inconsistent attempt history")
            latest[key] = record
        if resume:
            manifest.setdefault("resume_environments", []).append(dict(
                observed_at=now(), hardware=hardware_snapshot(client, ROOT), model_quantization=quantization))
        manifest.update(status="running",completed=None)
        save(manifest_path,manifest)
        pending_path = Path(str(output)+".pending.json")
        with output.open("ab") as file:
            if pending_path.exists():
                pending = read_object(pending_path)
                pending_key = pending["phase"], pending["model"], pending["prompt_id"]
                if pending.get("identity") != keys.get(pending_key) or pending["run_id"] != manifest["run_id"]:
                    raise ValueError("Unexpected pending attempt")
                saved_attempt = latest.get(pending_key, {}).get("attempt", 0)
                if pending["attempt"] == saved_attempt + 1:
                    pending.update(status="interrupted", raw_response=None, done=None, truncated=None,
                                   finish_reason=None, error_type="InterruptedAttempt",
                                   error_message="Client stopped before durable result; server outcome unknown")
                    file.write((json.dumps(pending,ensure_ascii=False)+"\n").encode())
                    file.flush()
                    os.fsync(file.fileno())
                    latest[pending_key] = pending
                elif pending["attempt"] != saved_attempt:
                    raise ValueError("Inconsistent pending attempt number")
                pending_path.unlink()
            for phase, model, row in plan:
                key = phase,model,row["prompt_id"]
                previous = latest.get(key,{})
                if previous and not (retry and previous["status"] in RETRYABLE):
                    continue
                timestamp = now()
                record = dict(run_id=manifest["run_id"], identity=keys[key], timestamp=timestamp,
                              phase=phase,model=model,model_digest=tags[model],prompt_id=row["prompt_id"],
                              prompt=row["prompt"],prompt_sha256=fingerprint(row["prompt"]),category=row["category"],
                              config_sha256=identity["config_sha256"],timeout=cfg.timeout,keep_alive=cfg.keep_alive,
                              system_sha256=fingerprint(cfg.system),attempt=previous.get("attempt",0)+1,
                              max_output_tokens=row["max_output_tokens"])
                save(pending_path,record)
                record.update(generate(client,row,model,cfg,lambda:observation(client)))
                file.write((json.dumps(record,ensure_ascii=False)+"\n").encode())
                file.flush()
                os.fsync(file.fileno())
                pending_path.unlink()
                latest[key] = record
                print(row["prompt_id"],model,phase,record["status"],flush=True)
        manifest.update(status="finished",completed=now(),latest_statuses=[r["status"] for r in latest.values()])
        save(manifest_path,manifest)
        return manifest
