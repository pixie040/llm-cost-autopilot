import json
from pathlib import Path

import httpx
import pytest

from scripts.benchmark_core import Config, generate, prompts

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data/benchmark_smoke.csv"


@pytest.mark.parametrize("content", ["category,prompt\nx,y","prompt_id,prompt,category\na,x,c\na,y,c",
                                      "prompt_id,prompt,category\na,x,c\nb, X ,c",
                                      "prompt_id,prompt,category,max_output_tokens\na,x,c,0"])
def test_invalid_csv(tmp_path, content):
    path = tmp_path / "bad.csv"
    path.write_text(content)
    with pytest.raises(ValueError):
        prompts(path, Config())


def test_payload_and_metrics():
    row = prompts(SAMPLE, Config())[0] | {"expected_answer":"private"}
    calls = []
    def handler(req):
        calls.append(json.loads(req.content))
        return httpx.Response(200,json=dict(response=" a\nb ",done=True,done_reason="length",eval_count=5,eval_duration=500000000))
    with httpx.Client(base_url="http://localhost",transport=httpx.MockTransport(handler)) as client:
        for model in Config().models:
            r = generate(client,row,model,Config(),dict)
            assert (r["raw_response"],r["status"],r["generation_tokens_per_second"]) == (" a\nb ","truncated",10)
    assert calls[0].pop("model") != calls[1].pop("model")
    assert calls[0] == calls[1] and calls[0]["stream"] is False
    assert "private" not in str(calls)

from scripts.benchmark_run import leakage, read_history, run
from app.classifier.splitting import load_verified_snapshot, read_object, verify_split


def mocked(calls, failure=None):
    def handle(req):
        if req.url.path == "/api/tags":
            return httpx.Response(200,json={"models":[{"name":m,"digest":m} for m in Config().models]})
        if req.url.path == "/api/version":
            return httpx.Response(200,json={"version":"mock"})
        if req.url.path == "/api/ps":
            return httpx.Response(200,json={"models":[]})
        body = json.loads(req.content)
        calls.append(body["model"])
        if failure:
            raise failure("simulated failure",request=req)
        return httpx.Response(200,json={"response":"[SIMULATED]\nanswer","done":True,"done_reason":"stop"})
    return httpx.Client(base_url="http://localhost",transport=httpx.MockTransport(handle))


@pytest.mark.parametrize("failure,status",[(httpx.ReadTimeout,"timeout"),(httpx.ConnectError,"connection_failure")])
def test_attempts_resume_and_retry(tmp_path,failure,status):
    output = tmp_path/"attempts.jsonl"
    calls = []
    with mocked(calls,failure) as client:
        run(client,SAMPLE,output,Config())
    assert calls == [Config().models[0]]*2+[Config().models[1]]*2
    assert all(r["status"] == status for r in read_history(output))
    with output.open("ab") as f:
        f.write(b'{"torn"')
    with mocked(calls) as client:
        run(client,SAMPLE,output,Config(),resume=True)
        assert len(calls)==4 and len(list(tmp_path.glob("*.partial")))==1
        run(client,SAMPLE,output,Config(),resume=True,retry=True)
        run(client,SAMPLE,output,Config(),resume=True,retry=True)
        assert len(calls)==8 and read_history(output)[-1]["attempt"]==2
        with pytest.raises(ValueError,match="Incompatible"):
            run(client,SAMPLE,output,Config(seed=4),resume=True)


def test_sealed_and_preflight(tmp_path):
    examples,_ = load_verified_snapshot(ROOT/"data/prompts_training_ai_assisted.csv",ROOT/"data/prompts_training_ai_assisted_manifest.json")
    sealed = verify_split(read_object(ROOT/"reports/classifier_split.json"),examples)["test"][0].record
    rows = prompts(SAMPLE,Config())
    rows[0]["template_group"] = sealed.template_group
    prior = tmp_path/"preflight.csv"
    prior.write_text("prompt_id,prompt,category\n"+"\n".join(f"old{i},A different {i} story,writing" for i in range(4)))
    rows[1]["prompt"] = "A different 1 story!"
    flags = leakage(rows,prior)["flags"]
    assert {r["kind"] for r in flags} == {"overlap","review_similarity"}
    assert sealed.prompt not in str(flags)


def test_blinded_mock_end_to_end(tmp_path):
    import csv
    from scripts.export_benchmark import export
    output = tmp_path/"paired.jsonl"
    calls = []
    with mocked(calls) as client:
        run(client,SAMPLE,output,Config())
        run(client,SAMPLE,output,Config(),resume=True)
    export(output,tmp_path/"export",42,True)
    with (tmp_path/"export/grading.csv").open(newline="") as f:
        grades = list(csv.DictReader(f))
    assert len(calls)==len(grades)==len({r["answer_id"] for r in grades})==4
    assert all("model" not in r and not r["correctness"] and r["response"]=="[SIMULATED]\nanswer" for r in grades)
    assert (tmp_path/"export/private_attempts.csv").exists()


def test_hardware_mode(tmp_path):
    cfg = Config(keep_alive=60)
    output = tmp_path/"hardware.jsonl"
    calls = []
    with mocked(calls) as client:
        run(client,SAMPLE,output,cfg,mode="hardware",limit=1)
    records = read_history(output)
    assert len(calls)==6
    assert [r["phase"] for r in records]==["first_access","warm_repeat"]*2+["alternating"]*2
    assert records[0]["memory_before"]["resident_tags"] == []
    assert records[0]["load_duration_ms"] is None


@pytest.mark.parametrize("body,status",[
    ({"response":"raw","done":True},"unknown"),
    ({"response":"raw","eval_count":3,"eval_duration":0},"unknown"),
    ({"done":True},"invalid_response")])
def test_missing_metadata(body,status):
    with httpx.Client(base_url="http://localhost",transport=httpx.MockTransport(lambda r:httpx.Response(200,json=body))) as client:
        record = generate(client,prompts(SAMPLE,Config())[0],Config().models[0],Config(),dict)
    assert record["status"]==status and record["generation_tokens_per_second"] is None


def test_interruption_and_identity_changes(tmp_path):
    path = tmp_path/"input.csv"
    path.write_bytes(SAMPLE.read_bytes())
    out = tmp_path/"interrupted.jsonl"
    calls = []
    with mocked(calls) as client:
        original = client.request
        def interrupt(method,url,**kwargs):
            if url == "/api/generate" and len(calls)==1:
                raise KeyboardInterrupt
            return original(method,url,**kwargs)
        client.request = interrupt
        with pytest.raises(KeyboardInterrupt):
            run(client,path,out,Config())
    assert len(read_history(out))==1
    with mocked(calls) as client:
        run(client,path,out,Config(),resume=True)
        assert len(calls)==3
        assert any(r["status"]=="interrupted" for r in read_history(out))
        run(client,path,out,Config(),resume=True,retry=True)
        assert len(calls)==4
        path.write_bytes(path.read_bytes().replace(b"fern",b"rose"))
        with pytest.raises(ValueError,match="Incompatible"):
            run(client,path,out,Config(),resume=True)
        path.write_bytes(SAMPLE.read_bytes())
        original = client.request
        def changed(method,url,**kwargs):
            if url == "/api/tags":
                return httpx.Response(200,request=httpx.Request(method,"http://localhost/api/tags"),
                        json={"models":[{"name":m,"digest":"changed"} for m in Config().models]})
            return original(method,url,**kwargs)
        client.request = changed
        with pytest.raises(ValueError,match="Incompatible"):
            run(client,path,out,Config(),resume=True)


def test_pilot_gate(tmp_path):
    calls = []
    with mocked(calls) as client, pytest.raises(ValueError,match="preflight"):
        run(client,SAMPLE,tmp_path/"pilot.jsonl",Config(),mode="pilot")
    assert not calls


def test_large_input_cannot_be_disguised_as_smoke(tmp_path):
    source = tmp_path / "oversized.csv"
    source.write_text("prompt_id,prompt,category\n" + "\n".join(f"s{i},Unique {i},test" for i in range(5)))
    calls = []
    with mocked(calls) as client:
        for mode in ("smoke", "hardware"):
            with pytest.raises(ValueError, match="four prompts"):
                run(client, source, tmp_path/"out.jsonl", Config(), mode=mode, limit=1)
    assert not calls


def test_stale_or_incomplete_approval_blocks_generation(tmp_path):
    prior = tmp_path / "prior.csv"
    prior.write_text("prompt_id,prompt,category\n"+"\n".join(f"old{i},Archived fixture {i},test" for i in range(4)))
    output = tmp_path / "fixture.jsonl"
    approval = tmp_path / "approval.json"
    calls = []
    with mocked(calls) as client:
        with pytest.raises(ValueError, match="Team approval pending") as pending:
            run(client,SAMPLE,output,Config(),mode="pilot",preflight=prior)
        digest = str(pending.value).split()[-1]
        valid = dict.fromkeys(("prompt_list","preflight","leakage","rubric","generation","go_no_go"),True)
        valid.update(reviewers=["fixture-a","fixture-b"],experiment_sha256=digest)
        for change in ({"reviewers":["fixture-a"," FIXTURE-A "]},{"experiment_sha256":"stale"},{"rubric":False}):
            approval.write_text(json.dumps(valid | change))
            with pytest.raises(ValueError,match="incomplete or mismatched"):
                run(client,SAMPLE,output,Config(),mode="pilot",preflight=prior,approval=approval)
    assert not calls and not output.exists()

def test_manifest_runtime_inventory(tmp_path, monkeypatch):
    from scripts import benchmark_hardware as hw
    import platform

    monkeypatch.setattr(hw, "windows_inventory", lambda: {
        "manufacturer":"Fixture manufacturer", "model":"Fixture laptop", "cpu_models":["Fixture CPU"],
        "physical_cores":[4, 4], "module_bytes":[4096, 4096], "gpu_names":["Fixture GPU"]})
    output = tmp_path/"metadata.jsonl"
    calls = []
    with mocked(calls) as client:
        original = client.request
        def inventory(method, url, **kwargs):
            if url == "/api/tags":
                tags = [{"name":model,"digest":model} for model in Config().models]
                tags[0]["details"] = {"quantization_level":"Q4_fixture"}
                return httpx.Response(200,request=httpx.Request(method,"http://localhost/api/tags"),
                                      json={"models":tags})
            return original(method,url,**kwargs)
        client.request = inventory
        manifest = run(client,SAMPLE,output,Config(),limit=1)
        hardware = manifest["hardware"]
        if hw.os.name == "nt":
            assert hardware["model"] == "Fixture laptop" and hardware["installed_ram_bytes"] == 8192
            assert hardware["physical_cpu_cores"] == 8 and hardware["gpu_names"] == ["Fixture GPU"]
        assert hardware["python_version"] == platform.python_version()
        assert hardware["before_execution"]["resident_tags"] == []
        assert manifest["model_quantization"] == dict(zip(Config().models,["Q4_fixture",None]))
        assert manifest["stream"] is False and manifest["num_gpu"] == 0
        assert manifest["output_budgets"] == {"smoke-clock":128}
        monkeypatch.setattr(hw, "command_output", lambda *args: None)
        monkeypatch.setattr(hw, "windows_inventory", dict)
        resumed = run(client,SAMPLE,output,Config(),limit=1,resume=True)
        later = resumed["resume_environments"][0]["hardware"]
        assert later["git_commit"] is None and later["installed_ram_bytes"] is None
        assert later["cpu_models"] is None and later["gpu_names"] is None
        assert resumed["hardware"] == hardware and len(calls) == 2
