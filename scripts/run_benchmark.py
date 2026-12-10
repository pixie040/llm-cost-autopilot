"""Run a paired local benchmark from the project root."""
import argparse
import csv
import json
from pathlib import Path

import httpx

from app.llm import InferenceError
from scripts.benchmark_core import Config
from scripts.benchmark_run import run


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--config",type=Path)
    parser.add_argument("--models",nargs=2)
    parser.add_argument("--base-url")
    parser.add_argument("--timeout",type=float)
    parser.add_argument("--resume",action="store_true")
    parser.add_argument("--retry",action="store_true",help="Retry recorded infrastructure failures on resume")
    parser.add_argument("--max-prompts",type=int)
    parser.add_argument("--mode",choices=["smoke","pilot","hardware"],default="smoke")
    parser.add_argument("--preflight",type=Path)
    parser.add_argument("--approval",type=Path)
    args = parser.parse_args()
    try:
        settings = json.loads(args.config.read_text(encoding="utf-8-sig")) if args.config else {}
        settings.update({k:v for k,v in vars(args).items() if k in {"timeout","base_url","models"} and v is not None})
        cfg = Config(**settings)
        with httpx.Client(base_url=cfg.base_url,timeout=cfg.timeout,trust_env=False) as client:
            run(client,args.input,args.output,cfg,mode=args.mode,limit=args.max_prompts,resume=args.resume,
                retry=args.retry,preflight=args.preflight,approval=args.approval)
    except (ValueError,OSError,InferenceError,csv.Error) as exc:
        parser.exit(1,f"Benchmark stopped: {exc}\n")


if __name__ == "__main__":
    main()
