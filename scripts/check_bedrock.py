"""Find Amazon Ergo on Bedrock and smoke-test it.

    .venv/Scripts/python scripts/check_bedrock.py            # scan regions
    .venv/Scripts/python scripts/check_bedrock.py --hello     # + converse + tool use

Prints: which regions list an "ergo" model, the model/inference-profile ids,
input modalities (does it take images?), and the exact error if access fails.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import boto3  # noqa: E402
from botocore.exceptions import BotoCoreError, ClientError  # noqa: E402

REGIONS = ["us-east-1", "us-west-2", "us-east-2", "eu-west-1", "eu-central-1", "ap-south-1", "ap-northeast-1",
           "ap-southeast-2"]


def scan() -> list[tuple[str, str, list[str]]]:
    found = []
    for r in REGIONS:
        b = boto3.client("bedrock", region_name=r)
        try:
            ms = b.list_foundation_models()["modelSummaries"]
        except (ClientError, BotoCoreError) as e:
            print(f"{r:15} ERROR {type(e).__name__}: {e}")
            continue
        hits = [m for m in ms if "ergo" in (m["modelId"] + m.get("modelName", "")).lower()]
        for m in hits:
            print(f"{r:15} MODEL   {m['modelId']}  name={m.get('modelName')} in={m.get('inputModalities')} "
                  f"types={m.get('inferenceTypesSupported')} lifecycle={m.get('modelLifecycle', {}).get('status')}")
            found.append((r, m["modelId"], m.get("inferenceTypesSupported", [])))
        try:
            profs = b.list_inference_profiles()["inferenceProfileSummaries"]
            for p in profs:
                if "ergo" in p["inferenceProfileId"].lower():
                    print(f"{r:15} PROFILE {p['inferenceProfileId']} (use this if the model is INFERENCE_PROFILE-only)")
                    found.append((r, p["inferenceProfileId"], ["PROFILE"]))
        except (ClientError, BotoCoreError):
            pass
        if not hits:
            print(f"{r:15} no ergo model listed")
    return found


def hello(region: str, model_id: str) -> None:
    from backend.llm import BedrockErgo, tool_result_message

    llm = BedrockErgo(model_id, region)
    tools = [{"name": "add", "description": "Add two integers.",
              "input_schema": {"type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
                               "required": ["a", "b"]}}]
    msgs = [{"role": "user", "content": [{"text": "Use the add tool to compute 480+120, then reply with one sentence."}]}]
    t = llm.converse("You are a terse assistant.", msgs, tools)
    print("turn1:", t.stop_reason, [(u.name, u.input) for u in t.tool_uses], f"{t.latency_ms}ms",
          t.input_tokens, t.output_tokens)
    if t.tool_uses:
        msgs += [t.message, tool_result_message([(u.id, {"result": u.input["a"] + u.input["b"]}, True)
                                                 for u in t.tool_uses])]
        t2 = llm.converse("You are a terse assistant.", msgs, tools)
        print("turn2:", t2.stop_reason, repr(t2.text[:200]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--hello", action="store_true")
    ap.add_argument("--region")
    ap.add_argument("--model")
    a = ap.parse_args()
    s = boto3.session.Session()
    print("credentials:", "found" if s.get_credentials() else "NONE", "| default region:", s.region_name)
    if a.model and a.region:
        found = [(a.region, a.model, [])]
    else:
        found = scan()
    if a.hello and found:
        # Ergo is INFERENCE_PROFILE-only: calling the bare model id fails, so prefer a
        # profile in the default region ("us." first, then "global."), else the first hit.
        home = a.region or s.region_name or "us-east-1"
        profs = [f for f in found if f[2] == ["PROFILE"] and f[0] == home]
        r, mid, _ = (sorted(profs, key=lambda f: not f[1].startswith("us."))[0] if profs else found[0])
        print(f"\nhello-world against {mid} in {r}")
        try:
            hello(r, mid)
        except Exception as e:  # noqa: BLE001
            print("hello-world FAILED:", e)
            if "Operation not allowed" in str(e):
                print("  -> Account-level block, not IAM. Typical cause: the AWS account is on the Free plan "
                      "(check: aws freetier get-account-plan-state). Upgrade to the Paid plan in Billing, or use "
                      "an account with Bedrock enabled.")
            sys.exit(1)
        from backend.llm import model_capabilities
        try:
            print("capabilities:", model_capabilities(mid, r))
        except Exception as e:  # noqa: BLE001
            print("capabilities lookup failed:", e)
