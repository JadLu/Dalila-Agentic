"""Offline checks for the generic components (LLMStep, ResultEnvelope).

    .venv/bin/python scripts/test_generic.py

1. They assemble and lint clean as part of a free-form flow.
2. Their embedded Python runs: it is executed here against stubbed `lfx` modules
   and a fake model, because the real platform is not available offline.
"""

import json
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fixtures  # noqa: E402

fixtures.require_marketplace()

from kb.assembler import assemble_flow  # noqa: E402
from kb.components import get_template  # noqa: E402
from kb.linter import lint_ir  # noqa: E402

FAILED = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {label} {detail}".rstrip())
    if not ok:
        FAILED.append(label)


# --------------------------------------------------------------------------- #
# 1. Assembly + lint
# --------------------------------------------------------------------------- #
def edge(s, so, t, tf):
    return {"source": s, "source_output": so, "target": t, "target_field": tf}


FLOW = {
    "name": "Ticket triage",
    "nodes": [
        {"id": "Webhook-in", "type": "Webhook"},
        {"id": "RequestParser-p", "type": "RequestParser"},
        {"id": "LanguageModelComponent-m", "type": "LanguageModelComponent"},
        {"id": "LLMStep-classify", "type": "LLMStep",
         "params": {"system_prompt": "Classify the ticket as billing or technical.",
                    "step_name": "category", "expect_json": True, "required_keys": "category"}},
        {"id": "LLMStep-answer", "type": "LLMStep",
         "params": {"system_prompt": "Answer according to the category.", "step_name": "answer"}},
        {"id": "ResultEnvelope-r", "type": "ResultEnvelope"},
        {"id": "OrchestratorCallback-crm", "type": "OrchestratorCallback"},
        {"id": "ChatOutput-out", "type": "ChatOutput"},
    ],
    "edges": [
        edge("Webhook-in", "output_data", "RequestParser-p", "webhook_data"),
        edge("RequestParser-p", "packet", "LLMStep-classify", "packet"),
        edge("LanguageModelComponent-m", "model_output", "LLMStep-classify", "llm"),
        edge("LLMStep-classify", "packet_out", "LLMStep-answer", "packet"),
        edge("LanguageModelComponent-m", "model_output", "LLMStep-answer", "llm"),
        edge("LLMStep-answer", "packet_out", "ResultEnvelope-r", "packet"),
        edge("ResultEnvelope-r", "response", "OrchestratorCallback-crm", "response"),
        edge("OrchestratorCallback-crm", "response_out", "ChatOutput-out", "input_value"),
    ],
}

lint = lint_ir(FLOW)
check("generic flow lints clean", lint["ok"] and not lint["warnings"], lint["summary"])
built = assemble_flow(FLOW)
check("generic flow assembles", len(built["data"]["nodes"]) == 8 and len(built["data"]["edges"]) == 8)
for ctype in ("LLMStep", "ResultEnvelope"):
    spec = get_template(ctype)["raw_node"]
    code = spec["template"]["code"]["value"]
    check(f"{ctype} code compiles", bool(compile(code, ctype, "exec")))
    check(f"{ctype} hash matches code", spec["metadata"]["code_hash"] == get_template(ctype)["code_hash"])
node = next(n for n in built["data"]["nodes"] if n["id"] == "LLMStep-classify")
check("prompt param reaches the node template",
      node["data"]["node"]["template"]["system_prompt"]["value"].startswith("Classify"))


# --------------------------------------------------------------------------- #
# 2. Run the embedded code
# --------------------------------------------------------------------------- #
class _Base:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def _stub_modules() -> None:
    def mod(name, **attrs):
        m = types.ModuleType(name)
        m.__dict__.update(attrs)
        sys.modules[name] = m
        return m

    class Component:
        status = None

    class Data(_Base):
        pass

    class Message(_Base):
        pass

    mod("lfx")
    mod("lfx.custom")
    mod("lfx.custom.custom_component")
    mod("lfx.custom.custom_component.component", Component=Component)
    mod("lfx.io", **{n: _Base for n in
                     ("BoolInput", "DataInput", "HandleInput", "IntInput", "MessageTextInput",
                      "MultilineInput", "Output")})
    mod("lfx.schema")
    mod("lfx.schema.data", Data=Data)
    mod("lfx.schema.message", Message=Message)


class FakeLLM:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = 0

    def invoke(self, _messages):
        self.calls += 1
        return types.SimpleNamespace(content=self.answers.pop(0), usage_metadata={})


def load(ctype: str):
    ns: dict = {}
    exec(get_template(ctype)["raw_node"]["template"]["code"]["value"], ns)
    return ns[ctype], ns


_stub_modules()
LLMStep, ns = load("LLMStep")
Data = sys.modules["lfx.schema.data"].Data


def step(llm, packet, **params):
    s = LLMStep()
    s.packet = Data(data=packet)
    s.llm = llm
    s.system_prompt = params.pop("system_prompt", "Do the task.")
    s.step_name = params.pop("step_name", "result")
    s.expect_json = params.pop("expect_json", False)
    s.required_keys = params.pop("required_keys", "")
    s.llm_retries = 0
    return s.run_step().data


base = {"ctx": {"language": "en"}, "raw_text": "I was charged twice", "error": None}

out = step(FakeLLM(["  hello  "]), base, step_name="greet")
check("plain answer stored under step name", out["steps"] == {"greet": "hello"}, str(out.get("steps")))

out = step(FakeLLM(['```json\n{"category": "billing"}\n```']), base,
           step_name="category", expect_json=True, required_keys="category")
check("fenced JSON parsed", out["steps"] == {"category": {"category": "billing"}}, str(out.get("steps")))

llm = FakeLLM(["not json at all", '{"category": "technical"}'])
out = step(llm, base, step_name="category", expect_json=True, required_keys="category")
check("bad JSON gets exactly one retry", llm.calls == 2 and out["steps"]["category"] == {"category": "technical"},
      f"calls={llm.calls}")

llm = FakeLLM(["nope", "still nope"])
out = step(llm, base, expect_json=True)
check("two bad answers -> INVALID_OUTPUT", (out.get("error") or {}).get("code") == "INVALID_OUTPUT" and llm.calls == 2)

llm = FakeLLM(['{"other": 1}', '{"other": 2}'])
out = step(llm, base, expect_json=True, required_keys="category")
check("missing required key is rejected", (out.get("error") or {}).get("code") == "INVALID_OUTPUT")

llm = FakeLLM(["never used"])
out = step(llm, {**base, "error": {"code": "INVALID_INPUT", "message": "x"}})
check("upstream error passes through untouched", llm.calls == 0 and out["error"]["code"] == "INVALID_INPUT")

out = step(FakeLLM(["second"]), {**base, "steps": {"first": "one"}}, step_name="second")
check("steps accumulate across a chain", out["steps"] == {"first": "one", "second": "second"})

seen_prompts = []
class Spy(FakeLLM):
    def invoke(self, messages):
        seen_prompts.append(messages[-1].content)
        return super().invoke(messages)
step(Spy(["ok"]), {**base, "steps": {"first": "one"}})
check("prompt carries request + earlier steps + language",
      "I was charged twice" in seen_prompts[0] and '"first": "one"' in seen_prompts[0]
      and "OUTPUT_LANGUAGE: English" in seen_prompts[0])

check("no model connected -> LLM_FAILURE",
      (step(None, base).get("error") or {}).get("code") == "LLM_FAILURE")

Envelope, _ = load("ResultEnvelope")
Message = sys.modules["lfx.schema.message"].Message


def envelope(packet):
    e = Envelope()
    e.packet = Data(data=packet)
    e.model_label = "gpt-4o"
    return json.loads(e.respond().text)


ok_env = envelope({"ctx": {"analysis_id": "a1", "request_id": "r1"}, "steps": {"answer": "hi"},
                   "usage": {"tokens_in": 5, "tokens_out": 7}})
check("envelope success carries steps as payload",
      ok_env["status"] == "success" and ok_env["payload"] == {"answer": "hi"} and ok_env["meta"]["tokens_out"] == 7)
err_env = envelope({"ctx": {}, "error": {"code": "LLM_FAILURE", "message": "boom"}})
check("envelope error carries the error", err_env["status"] == "error" and err_env["error"]["code"] == "LLM_FAILURE")

print()
if FAILED:
    print(f"FAILED: {FAILED}")
    sys.exit(1)
print("generic components OK")
