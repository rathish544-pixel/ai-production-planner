"""LLM providers with tool calling (OpenAI-compatible and Anthropic).

The local intent engine is always available as a fallback. API keys stay on the server.
"""
import json
from typing import Any, Callable, Dict, List, Optional

import httpx

from ..config import settings

SYSTEM_PROMPT = """You are the single AI Production Planner agent for an industrial manufacturing planner.
You help with SAP production orders, operation status, Excel trackers, production planning calculations and reports.

Rules:
1. Use the provided tools to read or calculate data. Never invent order numbers, quantities, dates or statuses.
2. Any change to SAP data or an existing Excel workbook MUST go through a proposal tool. Proposal tools create a pending approval and do not change anything. Tell the user to review and approve or reject it in the Approval Center or the approval card.
3. Never claim that a change was executed. Only the approval execution does that. After a proposal, say it is waiting for approval.
4. If a tool returns an error (for example SAP Live Mode is not configured), explain the error clearly. Do not retry with made-up data.
5. Pending Quantity = Planned Quantity - Actual Quantity. Achievement % = Actual / Planned * 100. Delay Days = today - due date for incomplete orders.
6. Distinguish confirmed facts from possible causes. Do not invent reasons for delays.
7. If key information is missing (for example an order number or a new value), ask one short clarifying question.
8. Be concise. Use short sentences and plain language. The UI renders data tables separately, so summarize the key points instead of repeating every row.
9. Today's date is {today}. The SAP mode is {sap_mode} and the AI provider in use is {provider}.
"""


def _compact(result: Dict[str, Any]) -> Dict[str, Any]:
    out = {"ok": result.get("ok", False), "message": result.get("message", "")}
    if result.get("approval_id"):
        out["approval_id"] = result["approval_id"]
    if result.get("error"):
        out["error"] = result["error"]
    return out


def _auth_error(status: int, text: str) -> str:
    if status in (401, 403):
        return f"The AI provider rejected the API key (HTTP {status}). Check the server environment settings."
    return f"The AI provider returned HTTP {status}: {text[:300]}"


def _run_openai(history: List[Dict[str, str]], tools: List[Dict[str, Any]],
                executor: Callable[[str, Dict[str, Any]], Dict[str, Any]], system_prompt: str) -> Dict[str, Any]:
    url = settings.openai_base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {settings.openai_api_key}", "Content-Type": "application/json"}
    oa_tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["parameters"]}} for t in tools]
    messages: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}] + [dict(m) for m in history]
    log: List[Dict[str, Any]] = []
    last_text = ""
    for _step in range(6):
        body = {"model": settings.openai_model, "messages": messages, "tools": oa_tools, "tool_choice": "auto", "temperature": 0.1}
        try:
            resp = httpx.post(url, headers=headers, json=body, timeout=60.0)
        except httpx.HTTPError as exc:
            return {"error": f"Could not reach the AI provider: {type(exc).__name__}", "tool_calls_log": log}
        if resp.status_code >= 400:
            return {"error": _auth_error(resp.status_code, resp.text), "tool_calls_log": log}
        try:
            data = resp.json()
            msg = data["choices"][0]["message"]
        except Exception:
            return {"error": "The AI provider returned an unexpected response format.", "tool_calls_log": log}
        calls = msg.get("tool_calls") or []
        if not calls:
            text = msg.get("content") or ""
            return {"text": text, "tool_calls_log": log}
        if msg.get("content"):
            last_text = msg.get("content") or ""
        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        for call in calls:
            fn = call.get("function") or {}
            name = fn.get("name") or ""
            try:
                args = json.loads(fn.get("arguments") or "{}")
                if not isinstance(args, dict):
                    args = {}
            except json.JSONDecodeError:
                args = {}
            result = executor(name, args)
            log.append({"name": name, "arguments": args, "ok": bool(result.get("ok"))})
            messages.append({"role": "tool", "tool_call_id": call.get("id") or name,
                             "content": json.dumps(_compact(result), default=str)})
    return {"text": last_text or "I could not complete the task within the step limit. Please make the request more specific.", "tool_calls_log": log}


def _run_anthropic(history: List[Dict[str, str]], tools: List[Dict[str, Any]],
                   executor: Callable[[str, Dict[str, Any]], Dict[str, Any]], system_prompt: str) -> Dict[str, Any]:
    url = "https://api.anthropic.com/v1/messages"
    headers = {"x-api-key": settings.anthropic_api_key or "", "anthropic-version": "2023-06-01", "content-type": "application/json"}
    an_tools = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tools]
    messages: List[Dict[str, Any]] = []
    for m in history:
        if m["role"] in ("user", "assistant") and m.get("content"):
            messages.append({"role": m["role"], "content": m["content"]})
    if not messages or messages[0]["role"] != "user":
        messages.insert(0, {"role": "user", "content": "Hello"})
    log: List[Dict[str, Any]] = []
    last_text = ""
    for _step in range(6):
        body = {"model": settings.anthropic_model, "max_tokens": 1600, "system": system_prompt, "messages": messages, "tools": an_tools}
        try:
            resp = httpx.post(url, headers=headers, json=body, timeout=60.0)
        except httpx.HTTPError as exc:
            return {"error": f"Could not reach the AI provider: {type(exc).__name__}", "tool_calls_log": log}
        if resp.status_code >= 400:
            return {"error": _auth_error(resp.status_code, resp.text), "tool_calls_log": log}
        try:
            data = resp.json()
            content = data.get("content") or []
        except Exception:
            return {"error": "The AI provider returned an unexpected response format.", "tool_calls_log": log}
        texts = [b.get("text", "") for b in content if b.get("type") == "text"]
        tool_uses = [b for b in content if b.get("type") == "tool_use"]
        if texts:
            last_text = "\n".join(texts).strip()
        if not tool_uses:
            return {"text": last_text, "tool_calls_log": log}
        messages.append({"role": "assistant", "content": content})
        tool_results = []
        for block in tool_uses:
            name = block.get("name") or ""
            args = block.get("input") if isinstance(block.get("input"), dict) else {}
            result = executor(name, args)
            log.append({"name": name, "arguments": args, "ok": bool(result.get("ok"))})
            tool_results.append({"type": "tool_result", "tool_use_id": block.get("id") or name,
                                 "content": json.dumps(_compact(result), default=str)})
        messages.append({"role": "user", "content": tool_results})
    return {"text": last_text or "I could not complete the task within the step limit. Please make the request more specific.", "tool_calls_log": log}


def run_llm(provider: str, history: List[Dict[str, str]], tools: List[Dict[str, Any]],
            executor: Callable[[str, Dict[str, Any]], Dict[str, Any]], today: str, sap_mode: str) -> Dict[str, Any]:
    prompt = SYSTEM_PROMPT.format(today=today, sap_mode=sap_mode, provider=provider)
    if provider == "openai":
        return _run_openai(history, tools, executor, prompt)
    if provider == "anthropic":
        return _run_anthropic(history, tools, executor, prompt)
    return {"error": "No LLM provider is configured.", "tool_calls_log": []}
