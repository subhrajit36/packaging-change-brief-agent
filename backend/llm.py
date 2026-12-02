"""The ONLY module that talks to a model provider.

Everything else calls `LLMClient.converse(...)` with Bedrock-Converse-shaped
messages and gets back a `Turn`. Swapping providers means changing this file.

Providers
  * `BedrockErgo`: Amazon Ergo via `bedrock-runtime.converse_stream`, tool use
    via `toolConfig`. Streams text/reasoning deltas to a callback so the UI can
    show the agent "thinking". Retries throttling with exponential backoff and
    tells the caller (so the UI can say "Bedrock is busy, retrying in 4s").
  * `ReplayLLM`: replays a recorded transcript (eval/fixtures/*.json). Used for
    offline development and as a labelled demo fallback; tool *results* are
    still computed live by our deterministic tools.

Every call returns usage + latency so the debug panel can show tokens/cost.
"""
from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol

from . import config

Message = dict[str, Any]  # Converse message: {"role": ..., "content": [...]}
DeltaCallback = Callable[[str, str], None]  # (kind: "text"|"reasoning", chunk)
RetryCallback = Callable[[int, float, str], None]  # (attempt, wait_s, error)

RETRYABLE = {"ThrottlingException", "ServiceUnavailableException", "ModelNotReadyException",
             "InternalServerException", "ModelTimeoutException"}


class LLMError(RuntimeError):
    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(f"{code}: {message}")
        self.code, self.retryable = code, retryable


@dataclass
class ToolUse:
    id: str
    name: str
    input: dict


@dataclass
class Turn:
    message: Message  # assistant message, to append to history verbatim
    text: str
    tool_uses: list[ToolUse]
    stop_reason: str
    input_tokens: int
    output_tokens: int
    latency_ms: int
    model: str
    retries: int = 0

    @property
    def cost_usd(self) -> float:
        return self.input_tokens / 1e6 * config.PRICE_IN_PER_M + self.output_tokens / 1e6 * config.PRICE_OUT_PER_M


class LLMClient(Protocol):
    name: str
    model: str

    def converse(self, system: str, messages: list[Message], tools: list[dict], *,
                 on_delta: DeltaCallback | None = None, on_retry: RetryCallback | None = None,
                 max_tokens: int = 4096) -> Turn: ...


def tool_config(tools: list[dict]) -> dict:
    """Our tool specs -> Converse `toolConfig`."""
    return {"tools": [{"toolSpec": {"name": t["name"], "description": t["description"],
                                    "inputSchema": {"json": t["input_schema"]}}} for t in tools],
            "toolChoice": {"auto": {}}}


def tool_result_message(results: list[tuple[str, dict, bool]]) -> Message:
    """[(toolUseId, json_payload, ok)] -> one user message with toolResult blocks."""
    return {"role": "user", "content": [
        {"toolResult": {"toolUseId": tid, "content": [{"json": payload}], "status": "success" if ok else "error"}}
        for tid, payload, ok in results]}


# ---------------------------------------------------------------- Bedrock / Ergo
class BedrockErgo:
    name = "bedrock"

    def __init__(self, model_id: str | None = None, region: str | None = None):
        import boto3
        from botocore.config import Config

        self.model = model_id or config.ERGO_MODEL_ID
        if not self.model:
            raise LLMError("ConfigError", "ERGO_MODEL_ID is not set. Run scripts/check_bedrock.py to find it.")
        # botocore's own retries are off: we retry ourselves so the UI can show it
        self.client = boto3.client("bedrock-runtime", region_name=region or config.AWS_REGION,
                                   config=Config(retries={"max_attempts": 1}, read_timeout=300))

    def converse(self, system, messages, tools, *, on_delta=None, on_retry=None, max_tokens=4096) -> Turn:
        from botocore.exceptions import ClientError

        attempt = 0
        while True:
            t0 = time.perf_counter()
            try:
                resp = self.client.converse_stream(
                    modelId=self.model, system=[{"text": system}], messages=messages,
                    toolConfig=tool_config(tools), inferenceConfig={"maxTokens": max_tokens},
                )
                turn = self._collect(resp["stream"], on_delta)
                turn.latency_ms = int((time.perf_counter() - t0) * 1000)
                turn.retries = attempt
                return turn
            except ClientError as e:
                code = e.response.get("Error", {}).get("Code", "ClientError")
                msg = e.response.get("Error", {}).get("Message", str(e))
                if code in RETRYABLE and attempt < 5:
                    attempt += 1
                    # exponential backoff with full jitter: 1, 2, 4, 8, 16 s caps
                    wait = random.uniform(0.5, min(16, 2 ** (attempt - 1)))
                    if on_retry:
                        on_retry(attempt, wait, code)
                    time.sleep(wait)
                    continue
                raise LLMError(code, msg, code in RETRYABLE) from e

    def _collect(self, stream, on_delta) -> Turn:
        """Assemble converse_stream events into one assistant message."""
        blocks: dict[int, dict] = {}
        stop, usage = "end_turn", {"inputTokens": 0, "outputTokens": 0}
        for ev in stream:
            if "contentBlockStart" in ev:
                i = ev["contentBlockStart"]["contentBlockIndex"]
                start = ev["contentBlockStart"].get("start", {})
                if "toolUse" in start:
                    blocks[i] = {"toolUse": {**start["toolUse"], "input_json": ""}}
            elif "contentBlockDelta" in ev:
                i = ev["contentBlockDelta"]["contentBlockIndex"]
                d = ev["contentBlockDelta"]["delta"]
                if "text" in d:
                    blocks.setdefault(i, {"text": ""})["text"] += d["text"]
                    if on_delta:
                        on_delta("text", d["text"])
                elif "toolUse" in d:
                    blocks[i]["toolUse"]["input_json"] += d["toolUse"].get("input", "")
                elif "reasoningContent" in d:
                    # reasoning blocks must be sent back unchanged (with signature) in multi-turn tool use
                    rc = d["reasoningContent"]
                    b = blocks.setdefault(i, {"reasoningContent": {"reasoningText": {"text": ""}}})
                    if "text" in rc:
                        b["reasoningContent"]["reasoningText"]["text"] += rc["text"]
                        if on_delta:
                            on_delta("reasoning", rc["text"])
                    if "signature" in rc:
                        b["reasoningContent"]["reasoningText"]["signature"] = rc["signature"]
                    if "redactedContent" in rc:
                        blocks[i] = {"reasoningContent": {"redactedContent": rc["redactedContent"]}}
            elif "messageStop" in ev:
                stop = ev["messageStop"].get("stopReason", "end_turn")
            elif "metadata" in ev:
                usage = ev["metadata"].get("usage", usage)
        content, tool_uses, text = [], [], ""
        for i in sorted(blocks):
            b = blocks[i]
            if "toolUse" in b:
                raw = b["toolUse"].pop("input_json") or "{}"
                try:
                    inp = json.loads(raw)
                except json.JSONDecodeError:
                    inp = {"_unparseable_input": raw}
                b["toolUse"]["input"] = inp
                tool_uses.append(ToolUse(b["toolUse"]["toolUseId"], b["toolUse"]["name"], inp))
            elif "text" in b:
                text += b["text"]
            content.append(b)
        return Turn({"role": "assistant", "content": content}, text, tool_uses, stop,
                    usage.get("inputTokens", 0), usage.get("outputTokens", 0), 0, self.model)


def model_capabilities(model_id: str | None = None, region: str | None = None) -> dict:
    """Ask the Bedrock control plane what the model accepts (image input etc.)."""
    import boto3

    b = boto3.client("bedrock", region_name=region or config.AWS_REGION)
    mid = model_id or config.ERGO_MODEL_ID
    try:
        d = b.get_foundation_model(modelIdentifier=mid)["modelDetails"]
    except Exception:  # inference profile ids are not foundation-model ids
        prof = b.get_inference_profile(inferenceProfileIdentifier=mid)
        arn = prof["models"][0]["modelArn"]
        d = b.get_foundation_model(modelIdentifier=arn.split("/")[-1])["modelDetails"]
    return {"input": d.get("inputModalities", []), "output": d.get("outputModalities", []),
            "streaming": d.get("responseStreamingSupported"), "inference_types": d.get("inferenceTypesSupported", [])}


# ---------------------------------------------------------------- Replay
class ReplayLLM:
    """Replays assistant turns from a recorded transcript, in order.

    Fixture format: {"runs": [[turn, ...], [turn, ...]]}, one list per agent run
    (first run, re-run after answers, ...). {"turns": [...]} is a single run.
    """

    name = "replay"

    def __init__(self, path: str | Path, run_index: int = 0):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        self.model = data.get("model", "replay")
        self.label = data.get("label", Path(path).stem)
        runs: list[list[dict]] = data.get("runs") or [data["turns"]]
        self.turns: list[dict] = runs[run_index] if run_index < len(runs) else []
        self.i = 0

    def converse(self, system, messages, tools, *, on_delta=None, on_retry=None, max_tokens=4096) -> Turn:
        if self.i >= len(self.turns):
            txt = "(no more recorded turns for this run)"
            return Turn({"role": "assistant", "content": [{"text": txt}]}, txt, [], "end_turn", 0, 0, 0, self.model)
        t = self.turns[self.i]
        self.i += 1
        content = t["message"]["content"]
        tool_uses = [ToolUse(b["toolUse"]["toolUseId"], b["toolUse"]["name"], b["toolUse"]["input"])
                     for b in content if "toolUse" in b]
        text = "".join(b.get("text", "") for b in content)
        if on_delta and text:
            on_delta("text", text)
        return Turn(t["message"], text, tool_uses, t.get("stop_reason", "tool_use" if tool_uses else "end_turn"),
                    t.get("input_tokens", 0), t.get("output_tokens", 0), t.get("latency_ms", 0), self.model)


class Recorder:
    """Wraps a client and saves every turn, so a real Ergo run becomes a replay fixture."""

    def __init__(self, inner: LLMClient, path: Path, label: str):
        self.inner, self.path, self.label = inner, path, label
        self.name, self.model = inner.name, inner.model
        self.runs: list[list[dict]] = [[]]

    def new_run(self) -> None:
        """Call between agent runs (first pass, re-run after answers)."""
        if self.runs[-1]:
            self.runs.append([])

    def converse(self, system, messages, tools, **kw) -> Turn:
        t = self.inner.converse(system, messages, tools, **kw)
        self.runs[-1].append({"message": t.message, "stop_reason": t.stop_reason, "input_tokens": t.input_tokens,
                              "output_tokens": t.output_tokens, "latency_ms": t.latency_ms})
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"model": self.model, "label": self.label, "runs": self.runs}, indent=1),
                             encoding="utf-8")
        return t


def get_client(provider: str | None = None, fixture: str | None = None, run_index: int = 0) -> LLMClient:
    provider = provider or config.LLM_PROVIDER
    if provider == "replay":
        fx = config.ROOT / "eval" / "fixtures"
        default = fx / "ergo_run1.json" if (fx / "ergo_run1.json").exists() else fx / "stub_partial.json"
        return ReplayLLM(fixture or config.REPLAY_FIXTURE or default, run_index)
    return BedrockErgo()
