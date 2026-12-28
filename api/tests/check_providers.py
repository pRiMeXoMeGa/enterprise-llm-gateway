"""Shows that one request format can reach every kind of provider, and that usage is counted the same way.

Needs: pip install anthropic botocore openai pydantic. Makes no network calls and needs no keys.
The small translators below are examples for the design. The product will have its own, tested the same way.
"""
import base64, json, warnings

import botocore.session
from anthropic.types import Message, MessageParam, TextBlockParam, ToolChoiceParam, ToolUnionParam
from botocore.validate import ParamValidator
from openai.types.chat import ChatCompletion, CompletionCreateParams
from pydantic import TypeAdapter

warnings.filterwarnings("ignore")
failed = total = 0


def check(name, ok, note=""):
    global failed, total
    total += 1; failed += not ok
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"  ({note})"))


PNG = base64.b64encode(b"\x89PNG example").decode()
REQUEST = {  # what an application sends to the Gateway, whoever answers
    "model": "chat-default", "max_completion_tokens": 500, "temperature": 0.2, "stop": ["END"], "tool_choice": "auto",
    "messages": [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": [{"type": "text", "text": "What is on this invoice?"}, {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{PNG}"}}]},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "find_invoice", "arguments": '{"number": 7}'}}]},
        {"role": "tool", "tool_call_id": "call_1", "content": "Paid on 3 May"}],
    "tools": [{"type": "function", "function": {"name": "find_invoice", "description": "Find an invoice", "parameters": {"type": "object", "properties": {"number": {"type": "integer"}}}}}],
    "gateway": {"tags": {"platform": "finance"}}}


def image(part):
    head, data = part["image_url"]["url"].split(",", 1)
    return head[5:].split(";")[0], data


def to_openai_style(r, model, forward_store):
    """OpenAI, Azure, SageMaker, vLLM and Ollama."""
    out = {k: v for k, v in r.items() if k != "gateway"} | {"model": model}
    return out | {"store": False} if forward_store else out


def to_claude(r, model):
    """Anthropic's Messages format: Anthropic, and Claude in Microsoft Foundry."""
    msgs = []
    for m in r["messages"]:
        if m["role"] == "system": continue
        if m["role"] == "tool":
            msgs.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]}]}); continue
        parts = [{"type": "text", "text": m["content"]}] if isinstance(m["content"], str) else [
            {"type": "text", "text": p["text"]} if p["type"] == "text" else
            {"type": "image", "source": {"type": "base64", "media_type": image(p)[0], "data": image(p)[1]}} for p in m["content"] or []]
        parts += [{"type": "tool_use", "id": c["id"], "name": c["function"]["name"], "input": json.loads(c["function"]["arguments"])} for c in m.get("tool_calls", [])]
        msgs.append({"role": m["role"], "content": parts})
    return {"model": model, "max_tokens": r["max_completion_tokens"], "temperature": r["temperature"], "stop_sequences": r["stop"], "messages": msgs,
            "system": [{"type": "text", "text": m["content"]} for m in r["messages"] if m["role"] == "system"], "tool_choice": {"type": "auto"},
            "tools": [{"name": t["function"]["name"], "description": t["function"]["description"], "input_schema": t["function"]["parameters"]} for t in r["tools"]]}


def to_bedrock(r, model):
    """Amazon Bedrock's Converse format, for Claude, Nova and others."""
    msgs = []
    for m in r["messages"]:
        if m["role"] == "system": continue
        if m["role"] == "tool":
            msgs.append({"role": "user", "content": [{"toolResult": {"toolUseId": m["tool_call_id"], "content": [{"text": m["content"]}]}}]}); continue
        parts = [{"text": m["content"]}] if isinstance(m["content"], str) else [
            {"text": p["text"]} if p["type"] == "text" else {"image": {"format": image(p)[0].split("/")[1], "source": {"bytes": base64.b64decode(image(p)[1])}}} for p in m["content"] or []]
        parts += [{"toolUse": {"toolUseId": c["id"], "name": c["function"]["name"], "input": json.loads(c["function"]["arguments"])}} for c in m.get("tool_calls", [])]
        msgs.append({"role": m["role"], "content": parts})
    return {"modelId": model, "messages": msgs, "system": [{"text": m["content"]} for m in r["messages"] if m["role"] == "system"],
            "inferenceConfig": {"maxTokens": r["max_completion_tokens"], "temperature": r["temperature"], "stopSequences": r["stop"]},
            "toolConfig": {"toolChoice": {"auto": {}}, "tools": [{"toolSpec": {"name": t["function"]["name"], "description": t["function"]["description"],
                           "inputSchema": {"json": t["function"]["parameters"]}}} for t in r["tools"]]}}


def valid(kind, value):
    try: TypeAdapter(kind).validate_python(value); return True
    except Exception as e: return str(e)[:300]


# --- Requests -----------------------------------------------------------------------------------------
converse = botocore.session.get_session().get_service_model("bedrock-runtime").operation_model("Converse").input_shape
for name, model, store in (("OpenAI and Azure", "gpt-5.6-luna", True), ("SageMaker, vLLM and Ollama", "qwen3", False)):
    out = to_openai_style(REQUEST, model, store)
    ok = valid(CompletionCreateParams, out)
    check(f"{name}: the request is valid, without our own fields", ok is True and "gateway" not in out and out.get("store", None) is (False if store else None), ok)
c = to_claude(REQUEST, "claude-sonnet-5")
results = [valid(MessageParam, m) for m in c["messages"]] + [valid(ToolUnionParam, t) for t in c["tools"]] + [valid(TextBlockParam, s) for s in c["system"]] + [valid(ToolChoiceParam, c["tool_choice"])]
check("Claude: the request is valid for Anthropic's library", all(r is True for r in results), [r for r in results if r is not True][:1])
b = to_bedrock(REQUEST, "eu.anthropic.claude-sonnet-5")
report = ParamValidator().validate(b, converse)
check("Bedrock: the request is valid for Amazon's library", not report.has_errors(), report.generate_report())
check("The image and tool result survive every translation", c["messages"][0]["content"][1]["source"]["data"] == PNG and b["messages"][0]["content"][1]["image"]["source"]["bytes"] == base64.b64decode(PNG)
      and c["messages"][2]["content"][0]["content"] == b["messages"][2]["content"][0]["toolResult"]["content"][0]["text"] == "Paid on 3 May")

# --- Replies: the same call, counted by three providers --------------------------------------------------
# 1,000 input tokens, of which 600 came from the provider's cache and 100 were written to it, then 50 output tokens.
openai_reply = ChatCompletion.model_validate({"id": "1", "object": "chat.completion", "created": 1, "model": "m", "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "Paid."}}],
    "usage": {"prompt_tokens": 1000, "completion_tokens": 50, "total_tokens": 1050, "prompt_tokens_details": {"cached_tokens": 600}}})
claude_reply = Message.model_validate({"id": "1", "type": "message", "role": "assistant", "model": "m", "stop_reason": "end_turn", "stop_sequence": None, "content": [{"type": "text", "text": "Paid."}],
    "usage": {"input_tokens": 300, "cache_read_input_tokens": 600, "cache_creation_input_tokens": 100, "output_tokens": 50}})
bedrock_reply = {"output": {"message": {"role": "assistant", "content": [{"text": "Paid."}]}}, "stopReason": "end_turn",
                 "usage": {"inputTokens": 300, "cacheReadInputTokens": 600, "cacheWriteInputTokens": 100, "outputTokens": 50, "totalTokens": 1050}}
FINISH = {"end_turn": "stop", "stop_sequence": "stop", "max_tokens": "length", "tool_use": "tool_calls", "refusal": "content_filter",
          "guardrail_intervened": "content_filter", "content_filtered": "content_filter"}
same = lambda text, why, total_input, cached, output: {"text": text, "finish": why, "input_tokens": total_input, "cached_input_tokens": cached, "output_tokens": output}
u, v = openai_reply.usage, claude_reply.usage
w = bedrock_reply["usage"]
rows = [same(openai_reply.choices[0].message.content, openai_reply.choices[0].finish_reason, u.prompt_tokens, u.prompt_tokens_details.cached_tokens, u.completion_tokens),
        # Claude and Bedrock leave cached tokens out of the input count, so they are added back.
        same(claude_reply.content[0].text, FINISH[claude_reply.stop_reason], v.input_tokens + v.cache_read_input_tokens + v.cache_creation_input_tokens, v.cache_read_input_tokens, v.output_tokens),
        same(bedrock_reply["output"]["message"]["content"][0]["text"], FINISH[bedrock_reply["stopReason"]], w["inputTokens"] + w["cacheReadInputTokens"] + w["cacheWriteInputTokens"], w["cacheReadInputTokens"], w["outputTokens"])]
check("The same call gives the same reply and token counts from every provider", rows[0] == rows[1] == rows[2], rows)
print(f"{total - failed} of {total} checks passed")
raise SystemExit(bool(failed))
