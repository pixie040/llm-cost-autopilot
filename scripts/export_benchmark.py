"""Export a finished run into a new folder for blinded evaluation."""
import argparse
import csv
import json
import random
import uuid
from pathlib import Path

from scripts.benchmark_run import locked, read_history, read_object, sha


def write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    with path.open("x",encoding="utf-8",newline="") as file:
        writer = csv.DictWriter(file,fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def export(results: Path, destination: Path, seed: int, analysis: bool = False) -> None:
    with locked(results):
        manifest = read_object(Path(str(results)+".manifest.json"))
        if manifest["status"] != "finished":
            raise ValueError("Run is unfinished")
        history = read_history(results)
        source_hash = sha(results)
    latest = {}
    for r in history:
        if r["run_id"] != manifest["run_id"]:
            raise ValueError("Mixed run IDs")
        latest[r["identity"],r["phase"]] = r
    answers = [r for r in latest.values() if isinstance(r["raw_response"],str)
               and r["status"] in {"completed","truncated","unknown"}]
    random.Random(seed).shuffle(answers)
    destination.mkdir(parents=True,exist_ok=False)
    grades, mapping = [], []
    for r in answers:
        anon = uuid.uuid4().hex
        grades.append(dict(answer_id=anon,prompt_id=r["prompt_id"],prompt=r["prompt"],response=r["raw_response"]))
        mapping.append(dict(answer_id=anon,prompt_id=r["prompt_id"],model=r["model"],phase=r["phase"],
                            attempt=r["attempt"],status=r["status"]))
    write_csv(destination/"grading.csv",["answer_id","prompt_id","prompt","response","correctness",
              "completeness","instruction_following","critical_error","essential_requirements_met","notes"],grades)
    write_csv(destination/"private_mapping.csv",["answer_id","prompt_id","model","phase","attempt","status"],mapping)
    if analysis:
        flattened = [{k:json.dumps(v,ensure_ascii=False) if isinstance(v,(list,dict)) else v
                      for k,v in r.items()} for r in history]
        write_csv(destination/"private_attempts.csv",sorted({k for r in history for k in r}),flattened)
    (destination/"export.json").write_text(json.dumps(dict(seed=seed,source_sha256=source_hash,
            run_id=manifest["run_id"],graded_answers=len(grades),attempt_count=len(history))),encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input",type=Path,required=True)
    parser.add_argument("--directory",type=Path,required=True)
    parser.add_argument("--seed",type=int,default=42)
    parser.add_argument("--analysis-csv",action="store_true")
    args = parser.parse_args()
    export(args.input,args.directory,args.seed,args.analysis_csv)
