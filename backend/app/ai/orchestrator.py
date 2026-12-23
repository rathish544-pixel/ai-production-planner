"""The single AI Production Planner orchestrator.

One agent handles every request. It either lets the configured LLM choose internal tools,
or uses the built-in deterministic intent router. Both paths call the same tools.
"""
import re
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models
from ..config import settings
from ..services.audit_service import iso_utc
from . import llm
from .tools import LLM_TOOL_SCHEMAS, ToolContext, execute_tool, route_local

COMMAND_KEYWORDS = re.compile(
    r"\b(update|sort|add|delete|remove|highlight|format|create|generate|find|filter|calculate|compare|pivot|duplicate|"
    r"duplicates|report|reports|pending|overdue|propose|set|change|plan|bottleneck|bottlenecks|capacity|priority|prioritize|"
    r"achievement|details|operation|operations|kpi|kpis|risk|material|remaining|missing|inconsistent|duplicate|sync|fetch|"
    r"summary|summaries|team|management|rows?|workbook|excel|tracker|pivot|late|open|completed)\b",
    re.IGNORECASE,
)

GREETING_ONLY = re.compile(r"^\s*(hi|hello|hey|help|thanks|thank you)[!. ]*\s*$", re.IGNORECASE)


class ConversationError(Exception):
    pass


def _owned_conversation(db: Session, user_id: str, conversation_id: Optional[str]) -> Optional[str]:
    if not conversation_id:
        return None
    row = db.scalars(select(models.ChatMessage).where(
        models.ChatMessage.conversation_id == conversation_id, models.ChatMessage.user_id == user_id).limit(1)).first()
    return conversation_id if row else None


def _history_rows(db: Session, user_id: str, conversation_id: str, limit: int = 14) -> List[models.ChatMessage]:
    rows = list(db.scalars(select(models.ChatMessage).where(
        models.ChatMessage.conversation_id == conversation_id, models.ChatMessage.user_id == user_id)
        .order_by(models.ChatMessage.created_at.desc(), models.ChatMessage.id.desc()).limit(limit)).all())
    rows.reverse()
    return rows


def _context_from_history(rows: List[models.ChatMessage]) -> Tuple[Optional[str], Optional[str]]:
    file_id = None
    order_id = None
    for row in reversed(rows):
        if row.role == "assistant":
            ctx = (row.data_json or {}).get("context") or {}
            if file_id is None and ctx.get("file_id"):
                file_id = ctx["file_id"]
            if order_id is None and ctx.get("order_id"):
                order_id = ctx["order_id"]
        if file_id is None:
            m = re.search(r'"file_id"\s*:\s*"([0-9a-f-]{36})"', row.content or "")
            if m:
                file_id = m.group(1)
    return file_id, order_id


def _compact_log(log: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for item in log:
        entry = {"name": item.get("name", ""), "arguments": item.get("arguments") or {}, "ok": bool(item.get("ok"))}
        if item.get("approval_id"):
            entry["approval_id"] = item["approval_id"]
        out.append(entry)
    return out


def process_chat(db: Session, user: models.User, message: str, conversation_id: Optional[str] = None,
                 attachment_file_id: Optional[str] = None) -> Dict[str, Any]:
    message = (message or "").strip()
    owned = _owned_conversation(db, user.id, conversation_id)
    if owned is None:
        owned = models.uid()
    conv_id = owned
    history_rows = _history_rows(db, user.id, conv_id) if conversation_id and owned == conversation_id else []
    ctx_file, ctx_order = _context_from_history(history_rows)

    # Store the user message before running tools so the conversation is never lost.
    user_msg = models.ChatMessage(conversation_id=conv_id, user_id=user.id, role="user", content=message or "[attached file]",
                                  data_json={"attachment_file_id": attachment_file_id} if attachment_file_id else {},
                                  created_at=models.utcnow())
    db.add(user_msg)
    db.commit()

    ctx = ToolContext(db=db, user=user, file_id_hint=attachment_file_id or ctx_file, order_hint=ctx_order)
    blocks: List[Dict[str, Any]] = []
    tool_log: List[Dict[str, Any]] = []
    messages: List[str] = []

    def executor(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        result = execute_tool(ctx, name, args)
        entry = {"name": name, "arguments": args, "ok": bool(result.get("ok")), "message": result.get("message", "")}
        if result.get("approval_id"):
            entry["approval_id"] = result["approval_id"]
        tool_log.append(entry)
        blocks.extend(result.get("blocks") or [])
        if result.get("message"):
            messages.append(result["message"])
        return result

    provider = settings.active_ai_provider
    provider_used = "local"
    final_text = ""

    if provider in {"openai", "anthropic"}:
        history: List[Dict[str, str]] = [{"role": r.role, "content": r.content} for r in history_rows if r.role in {"user", "assistant"} and r.content]
        content_for_llm = message or "I uploaded a workbook. Please read it."
        if attachment_file_id:
            content_for_llm += f"\n[Attached workbook file_id: {attachment_file_id}]"
        history.append({"role": "user", "content": content_for_llm})
        try:
            result = llm.run_llm(provider, history, LLM_TOOL_SCHEMAS, executor, ctx.today.isoformat(), settings.sap_mode)
        except Exception as exc:  # Provider failure must be visible and must fall back safely.
            result = {"error": f"{type(exc).__name__}: {exc}", "tool_calls_log": []}
        if result.get("error"):
            if tool_log:
                # Tools ran before the provider failed. Keep their results and approval cards visible;
                # do not run the command again through the built-in router (that would duplicate proposals).
                blocks.insert(0, {"type": "note", "tone": "warning", "title": "AI provider unavailable",
                                  "text": f"The configured AI provider ({provider}) failed after some steps: {result['error']} "
                                          "The steps below completed before the failure. Review any approval card before you act."})
                final_text = "\n\n".join(messages) if messages else "Some steps completed before the AI provider failed. Send the request again to retry."
                provider_used = "local"
                provider = "done"
            else:
                blocks.insert(0, {"type": "note", "tone": "warning", "title": "AI provider unavailable",
                                  "text": f"The configured AI provider ({provider}) failed: {result['error']} "
                                          f"I used the built-in intent engine for this request."})
                provider_used = "local"
                final_text = ""
                provider = "local"
        else:
            provider_used = provider
            final_text = (result.get("text") or "").strip()
            if not tool_log and not final_text:
                final_text = "I could not complete that request. Please rephrase it or type 'help' for examples."
            if not final_text and tool_log:
                final_text = messages[-1] if messages else "Here is what I found."

    if provider == "local":
        calls: List[Tuple[str, Dict[str, Any]]] = []
        msg_text = message.strip()
        if attachment_file_id:
            calls.append(("excel_read", {}))
            if msg_text and not GREETING_ONLY.match(msg_text) and COMMAND_KEYWORDS.search(msg_text):
                routed = route_local(msg_text, ctx)
                for name, args in routed:
                    if name == "excel_read" and calls:
                        continue
                    calls.append((name, args))
        elif msg_text:
            calls = route_local(msg_text, ctx)
        else:
            calls = [("help", {})]
        # Avoid showing the same block twice if a tool is repeated by the router.
        seen_calls = set()
        for name, args in calls:
            sig = (name, repr(sorted(args.items(), key=lambda kv: kv[0])))
            if sig in seen_calls:
                continue
            seen_calls.add(sig)
            executor(name, args)
        final_text = "\n\n".join(messages) if messages else "Done."

    # Ensure every block is serializable by the database layer.
    blocks = [b for b in blocks if isinstance(b, dict)]
    assistant_msg = models.ChatMessage(conversation_id=conv_id, user_id=user.id, role="assistant", content=final_text,
                                       data_json={"blocks": blocks, "tool_calls": _compact_log(tool_log),
                                                  "provider": provider_used,
                                                  "context": {"file_id": ctx.file_id_hint, "order_id": ctx.order_hint}},
                                       created_at=models.utcnow())
    db.add(assistant_msg)
    now = models.utcnow()
    task = models.TaskHistory(user_id=user.id, conversation_id=conv_id, command=message or "[attached file]",
                              intent=",".join(sorted({t["name"] for t in tool_log})) or "chat",
                              status="completed" if all(t["ok"] for t in tool_log) else "completed_with_attention",
                              result_summary=final_text[:1000], tool_calls_json=_compact_log(tool_log),
                              provider=provider_used, created_at=now, completed_at=models.utcnow())
    db.add(task)
    db.commit()
    return {
        "conversation_id": conv_id,
        "user_message_id": user_msg.id,
        "assistant_message_id": assistant_msg.id,
        "message": final_text,
        "blocks": blocks,
        "tool_calls": _compact_log(tool_log),
        "provider": provider_used,
        "intent": task.intent,
        "created_at": iso_utc(now),
    }


def list_conversations(db: Session, user_id: str, limit: int = 40) -> List[Dict[str, Any]]:
    rows = list(db.scalars(select(models.ChatMessage).where(models.ChatMessage.user_id == user_id)
                           .order_by(models.ChatMessage.created_at.desc()).limit(600)).all())
    convs: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        cid = row.conversation_id
        item = convs.get(cid)
        if item is None:
            item = {"id": cid, "title": "", "preview": "", "message_count": 0, "last_message_at": iso_utc(row.created_at)}
            convs[cid] = item
        item["message_count"] += 1
        if row.role == "user" and not item["title"]:
            item["title"] = (row.content or "New conversation")[:80]
        if not item["preview"] and row.role == "assistant":
            item["preview"] = (row.content or "")[:120]
    result = list(convs.values())
    result.sort(key=lambda c: c["last_message_at"] or "", reverse=True)
    return result[:limit]


def get_conversation(db: Session, user_id: str, conversation_id: str) -> Optional[Dict[str, Any]]:
    rows = list(db.scalars(select(models.ChatMessage).where(
        models.ChatMessage.conversation_id == conversation_id, models.ChatMessage.user_id == user_id)
        .order_by(models.ChatMessage.created_at.asc()).limit(400)).all())
    if not rows:
        return None
    return {
        "id": conversation_id,
        "messages": [{
            "id": r.id, "role": r.role, "content": r.content, "blocks": (r.data_json or {}).get("blocks", []) if r.role == "assistant" else [],
            "tool_calls": (r.data_json or {}).get("tool_calls", []), "provider": (r.data_json or {}).get("provider"),
            "created_at": iso_utc(r.created_at),
        } for r in rows],
    }
