from datetime import datetime, timedelta
import hashlib
import re
from threading import Lock
from typing import Dict, List, Optional
from uuid import uuid4

import openai
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from cv_processor import CVProcessor
from database import get_db
from dependencies import get_user_from_session
from models import ChatSession, User

router = APIRouter(
    prefix="/api/chat",
    tags=["chat"],
    responses={404: {"description": "Route not found"}},
)

CV_CACHE_TTL_SECONDS = 60 * 60  # 1 hour
MAX_HISTORY_MESSAGES = 8
MAX_HISTORY_CHARACTERS = 2400
MAX_CONTEXT_MESSAGE_LENGTH = 400
MAX_STORED_MESSAGES = 60
OPENAI_RATE_LIMIT_COOLDOWN_SECONDS = 25

_cv_info_cache: Dict[int, Dict[str, any]] = {}
_cv_cache_lock = Lock()
_openai_rate_limited_until: Optional[datetime] = None
_openai_rate_limit_lock = Lock()


class ChatMessageRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    session_id: Optional[str] = None
    interview_type: Optional[str] = Field(default="general")


def _serialize_session(session: ChatSession, include_messages: bool = False) -> Dict[str, any]:
    data = {
        "id": session.id,
        "title": session.title,
        "interview_type": session.interview_type,
        "created_at": session.created_at.isoformat() if session.created_at else None,
        "updated_at": session.updated_at.isoformat() if session.updated_at else None,
    }
    if include_messages:
        data["messages"] = session.messages or []
    return data


def _generate_title(message: str, fallback: Optional[str] = None) -> str:
    if message:
        first_line = message.strip().splitlines()[0]
        if first_line:
            return (first_line[:60] + "...") if len(first_line) > 60 else first_line
    return fallback or "New Conversation"


def _truncate_text(value, limit: int) -> Optional[str]:
    if isinstance(value, str) and len(value) > limit:
        return value[: limit - 3].rstrip() + "..."
    return value if isinstance(value, str) else value


def _limit_str_list(items, max_items: int, item_limit: int) -> List[str]:
    limited: List[str] = []
    for entry in items[:max_items]:
        if entry:
            limited.append(_truncate_text(str(entry), item_limit) or "")
    return [item for item in limited if item]


def _sanitize_cv_payload(payload: Dict[str, any]) -> Dict[str, any]:
    if not isinstance(payload, dict):
        return {}

    sanitized: Dict[str, any] = {
        "name": _truncate_text(payload.get("name"), 120),
        "email": _truncate_text(payload.get("email"), 120),
        "phone": _truncate_text(payload.get("phone"), 40),
        "headline": _truncate_text(payload.get("headline"), 160),
        "location": _truncate_text(payload.get("location"), 160),
        "summary": _truncate_text(payload.get("summary"), 400),
    }

    skills_block = payload.get("skills") or {}
    if isinstance(skills_block, dict):
        sanitized_skills = {}
        for category, values in skills_block.items():
            if isinstance(values, list):
                sanitized_skills[category] = _limit_str_list(values, 5, 40)
            elif values:
                sanitized_skills[category] = [_truncate_text(str(values), 40)]
            else:
                sanitized_skills[category] = []
        sanitized["skills"] = sanitized_skills
    elif isinstance(skills_block, list):
        sanitized["skills"] = _limit_str_list(skills_block, 10, 40)
    else:
        sanitized["skills"] = []

    experience_block = payload.get("experience") or []
    sanitized_experience: List[Dict[str, any]] = []
    for entry in experience_block[:3]:
        if isinstance(entry, dict):
            sanitized_experience.append(
                {
                    "role": _truncate_text(entry.get("role"), 80),
                    "company": _truncate_text(entry.get("company"), 80),
                    "period": _truncate_text(entry.get("period"), 60),
                    "location": _truncate_text(entry.get("location"), 60),
                    "achievements": _limit_str_list(entry.get("achievements") or [], 2, 120),
                }
            )
        elif entry:
            sanitized_experience.append({"role": _truncate_text(str(entry), 120)})
    sanitized["experience"] = sanitized_experience

    education_block = payload.get("education") or []
    sanitized_education: List[Dict[str, any]] = []
    for entry in education_block[:2]:
        if isinstance(entry, dict):
            sanitized_education.append(
                {
                    "institution": _truncate_text(entry.get("institution"), 120),
                    "degree": _truncate_text(entry.get("degree"), 120),
                    "period": _truncate_text(entry.get("period"), 80),
                    "details": _truncate_text(entry.get("details"), 160),
                }
            )
        elif entry:
            sanitized_education.append({"institution": _truncate_text(str(entry), 160)})
    sanitized["education"] = sanitized_education

    projects_block = payload.get("projects") or []
    sanitized_projects: List[Dict[str, any]] = []
    for entry in projects_block[:2]:
        if isinstance(entry, dict):
            sanitized_projects.append(
                {
                    "name": _truncate_text(entry.get("name"), 80),
                    "description": _truncate_text(entry.get("description"), 200),
                    "technologies": _limit_str_list(entry.get("technologies") or [], 3, 40),
                    "impact": _truncate_text(entry.get("impact"), 160),
                }
            )
        elif entry:
            sanitized_projects.append({"name": _truncate_text(str(entry), 80)})
    sanitized["projects"] = sanitized_projects

    certs_block = payload.get("certifications") or []
    sanitized_certs: List[Dict[str, any]] = []
    for entry in certs_block[:2]:
        if isinstance(entry, dict):
            sanitized_certs.append(
                {
                    "name": _truncate_text(entry.get("name"), 120),
                    "issuer": _truncate_text(entry.get("issuer"), 120),
                    "year": _truncate_text(entry.get("year"), 20),
                }
            )
        elif entry:
            sanitized_certs.append({"name": _truncate_text(str(entry), 120)})
    sanitized["certifications"] = sanitized_certs

    return sanitized


def _compute_cv_hash(cv_blob) -> Optional[str]:
    if not cv_blob:
        return None
    try:
        return hashlib.sha1(cv_blob).hexdigest()
    except Exception:
        return None


def _get_cached_cv_info(user_id: int, cv_hash: Optional[str]) -> Optional[Dict[str, any]]:
    if not user_id or not cv_hash:
        return None
    with _cv_cache_lock:
        cached = _cv_info_cache.get(user_id)
        if not cached or cached.get("hash") != cv_hash:
            return None
        cached_at = cached.get("timestamp")
        if not cached_at or (datetime.utcnow() - cached_at).total_seconds() > CV_CACHE_TTL_SECONDS:
            _cv_info_cache.pop(user_id, None)
            return None
        return cached.get("data")


def _store_cv_cache(user_id: int, cv_hash: Optional[str], data: Dict[str, any]) -> None:
    if not user_id or not cv_hash:
        return
    with _cv_cache_lock:
        _cv_info_cache[user_id] = {
            "hash": cv_hash,
            "timestamp": datetime.utcnow(),
            "data": data,
        }


def _remaining_rate_limit_cooldown() -> Optional[int]:
    with _openai_rate_limit_lock:
        if _openai_rate_limited_until and _openai_rate_limited_until > datetime.utcnow():
            remaining = _openai_rate_limited_until - datetime.utcnow()
            return max(1, int(remaining.total_seconds()))
    return None


def _start_rate_limit_cooldown(seconds: Optional[int] = None) -> None:
    global _openai_rate_limited_until
    wait_seconds = max(seconds or OPENAI_RATE_LIMIT_COOLDOWN_SECONDS, OPENAI_RATE_LIMIT_COOLDOWN_SECONDS)
    with _openai_rate_limit_lock:
        _openai_rate_limited_until = datetime.utcnow() + timedelta(seconds=wait_seconds)


def _parse_retry_after_seconds(error_text: str) -> Optional[int]:
    if not error_text:
        return None
    lowered = error_text.lower()
    for pattern in [r"try again in\s+([0-9]+)s", r"in\s+([0-9]+)\s*(seconds|secs|s)"]:
        match = re.search(pattern, lowered)
        if match:
            try:
                return int(match.group(1))
            except (IndexError, ValueError):
                continue
    return None


def _build_context_history(history: List[Dict[str, any]]) -> List[Dict[str, str]]:
    if not history:
        return []
    context: List[Dict[str, str]] = []
    total_chars = 0
    for message in reversed(history):
        role = message.get("role", "assistant")
        content = message.get("content", "")
        if not content:
            continue
        clipped_content = content[-MAX_CONTEXT_MESSAGE_LENGTH:]
        total_chars += len(clipped_content)
        context.append({"role": role, "content": clipped_content})
        if len(context) >= MAX_HISTORY_MESSAGES or total_chars >= MAX_HISTORY_CHARACTERS:
            break
    return list(reversed(context))


def _collect_cv_info(user: User) -> Dict[str, any]:
    if not user.cv:
        return {}
    user_id = getattr(user, "id", None)
    try:
        cv_bytes = bytes(user.cv)
    except Exception:
        return {}
    cv_hash = _compute_cv_hash(cv_bytes)
    cached = _get_cached_cv_info(user_id, cv_hash)
    if cached:
        return cached

    processor = CVProcessor()
    if hasattr(processor, "openai_available"):
        processor.openai_available = False
    try:
        cv_text = processor.extract_text_from_pdf(cv_bytes)
        if not cv_text:
            return {}
        parsed = processor.extract_key_info(cv_text) or {}
        sanitized = _sanitize_cv_payload(parsed)
        _store_cv_cache(user_id, cv_hash, sanitized)
        return sanitized
    except Exception as exc:  # pragma: no cover - defensive
        print(f"Error extracting CV info for chat: {exc}")
        return {}


def _summarize_roadmap(roadmap) -> str:
    if not roadmap:
        return ""
    plans = roadmap if isinstance(roadmap, list) else [roadmap]
    if not plans:
        return ""
    summary_lines: List[str] = []
    plan = plans[0]
    target = plan.get("target_role")
    timeframe = plan.get("timeframe_months")
    if target or timeframe:
        summary_lines.append(
            f"Primary learning goal: {target or 'unspecified role'} in {timeframe or '?'} months."
        )
    phases: List[Dict[str, any]] = plan.get("phases", []) if isinstance(plan, dict) else []
    for phase in phases[:3]:
        phase_name = phase.get("name") or phase.get("duration")
        focus = phase.get("focus")
        if phase_name or focus:
            summary_lines.append(f"{phase_name or 'Phase'} focus: {focus or 'General upskilling'}")
    return " ".join(summary_lines)


def _create_system_prompt(user: User, interview_type: str) -> str:
    role_name = user.role.name if getattr(user, "role", None) else "Not specified"
    profile_summary = "; ".join(
        filter(
            None,
            [
                f"Name: {user.name}",
                f"Email: {user.email}",
                f"Role: {role_name}",
                f"Username: {user.username or 'N/A'}",
                f"Job title: {user.job_title or 'Not provided'} at {user.company_name or 'N/A'}",
                f"User note: {_truncate_text(user.message or 'None', 140)}",
            ],
        )
    )

    lines: List[str] = [
        "You are an AI career coach using the provided profile, CV highlights, and learning roadmap to guide the user.",
        f"Interview focus: {interview_type or 'general'}.",
        "Answer in under 180 words across two concise paragraphs with at least two actionable tips.",
        "Only use information listed below and say when details are missing.",
        f"Profile: {profile_summary}",
    ]

    cv_info = _collect_cv_info(user)
    if cv_info:
        skills_block = cv_info.get("skills")
        flattened_skills: List[str] = []
        if isinstance(skills_block, dict):
            for value in skills_block.values():
                if isinstance(value, list):
                    flattened_skills.extend(value)
                elif value:
                    flattened_skills.append(str(value))
        elif isinstance(skills_block, list):
            flattened_skills = [str(val) for val in skills_block if val]
        deduped_skills = list(dict.fromkeys(flattened_skills))
        if deduped_skills:
            lines.append(f"Skills: {', '.join(deduped_skills[:8])}")

        summary = cv_info.get("summary")
        if summary:
            lines.append(f"CV summary: {_truncate_text(summary, 220)}")

        experience_entries: List[str] = []
        for exp in (cv_info.get("experience") or [])[:2]:
            if isinstance(exp, dict):
                role = exp.get("role") or "Role"
                company = exp.get("company") or "Company"
                period = exp.get("period") or "n/a"
                experience_entries.append(f"{role} at {company} ({period})")
        if experience_entries:
            lines.append(f"Experience: {' | '.join(experience_entries)}")

        education_entries: List[str] = []
        for edu in (cv_info.get("education") or [])[:2]:
            if isinstance(edu, dict):
                school = edu.get("institution") or "School"
                degree = edu.get("degree") or "Degree"
                education_entries.append(f"{degree} at {school}")
        if education_entries:
            lines.append(f"Education: {' | '.join(education_entries)}")

    roadmap_summary = _summarize_roadmap(user.career_roadmap)
    if roadmap_summary:
        lines.append(f"Roadmap: {roadmap_summary}")

    lines.append("Reference only these facts and avoid inventing content.")
    return "\n".join(lines)


@router.get("/sessions")
async def list_sessions(
    user: Dict[str, any] = Depends(get_user_from_session),
    db: Session = Depends(get_db),
):
    user_id = user["id"] if isinstance(user, dict) else user.id
    sessions = (
        db.query(ChatSession)
        .filter(ChatSession.user_id == user_id)
        .order_by(ChatSession.updated_at.desc())
        .all()
    )
    return [_serialize_session(session) for session in sessions]


@router.get("/sessions/{session_id}")
async def get_session_detail(
    session_id: str,
    user: Dict[str, any] = Depends(get_user_from_session),
    db: Session = Depends(get_db),
):
    user_id = user["id"] if isinstance(user, dict) else user.id
    session = (
        db.query(ChatSession)
        .filter(ChatSession.id == session_id, ChatSession.user_id == user_id)
        .first()
    )
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return _serialize_session(session, include_messages=True)


@router.post("/message")
async def send_message(
    payload: ChatMessageRequest,
    user: Dict[str, any] = Depends(get_user_from_session),
    db: Session = Depends(get_db),
):
    trimmed_message = payload.message.strip()
    if not trimmed_message:
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    user_id = user["id"] if isinstance(user, dict) else user.id
    db_user = db.query(User).filter(User.id == user_id).first()
    if not db_user:
        raise HTTPException(status_code=404, detail="User not found")

    session: Optional[ChatSession] = None
    if payload.session_id:
        session = (
            db.query(ChatSession)
            .filter(ChatSession.id == payload.session_id, ChatSession.user_id == user_id)
            .first()
        )
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

    if session is None:
        session = ChatSession(
            id=str(uuid4()),
            user_id=user_id,
            title=_generate_title(trimmed_message),
            interview_type=payload.interview_type or "general",
            messages=[],
        )
        db.add(session)
        db.flush()
    elif not session.interview_type and payload.interview_type:
        session.interview_type = payload.interview_type

    history = session.messages or []
    context_history = _build_context_history(history)

    system_prompt = _create_system_prompt(db_user, session.interview_type or payload.interview_type or "general")
    openai_messages = [{"role": "system", "content": system_prompt}]
    for message in context_history:
        role = message.get("role", "assistant")
        content = message.get("content", "")
        if content:
            openai_messages.append({"role": role, "content": content})
    openai_messages.append({"role": "user", "content": trimmed_message})

    cooldown_seconds = _remaining_rate_limit_cooldown()
    if cooldown_seconds:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit reached. Please wait {cooldown_seconds} seconds and try again.",
        )

    try:
        ai_response = openai.chat.completions.create(
            model="gpt-4o-mini",
            temperature=0.4,
            max_tokens=400,
            messages=openai_messages,
        )
        assistant_reply = ai_response.choices[0].message.content.strip()
    except Exception as exc:  # pragma: no cover - network issues
        error_text = str(exc)
        status_code = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)
        is_rate_limited = (status_code == 429) or ("rate limit" in error_text.lower())
        if is_rate_limited:
            wait_seconds = _parse_retry_after_seconds(error_text) or OPENAI_RATE_LIMIT_COOLDOWN_SECONDS
            _start_rate_limit_cooldown(wait_seconds)
            print(f"Chat completion rate limit: {exc}")
            raise HTTPException(
                status_code=429,
                detail="Rate limit reached. Please wait a few seconds and try again.",
            )
        print(f"Chat completion error: {exc}")
        raise HTTPException(status_code=500, detail="Failed to generate response. Please try again.")

    now_iso = datetime.utcnow().isoformat()
    updated_messages = history + [
        {"role": "user", "content": trimmed_message, "timestamp": now_iso},
        {"role": "assistant", "content": assistant_reply, "timestamp": datetime.utcnow().isoformat()},
    ]
    session.messages = updated_messages[-MAX_STORED_MESSAGES:]
    session.updated_at = datetime.utcnow()
    if not session.title or session.title.lower().startswith("new conversation"):
        session.title = _generate_title(trimmed_message, session.title)

    db.add(session)
    db.commit()
    db.refresh(session)

    return _serialize_session(session, include_messages=True)
