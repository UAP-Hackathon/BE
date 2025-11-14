from datetime import datetime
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


def _collect_cv_info(user: User) -> Dict[str, any]:
    if not user.cv:
        return {}
    processor = CVProcessor()
    try:
        cv_text = processor.extract_text_from_pdf(user.cv)
        if not cv_text:
            return {}
        return processor.extract_key_info(cv_text) or {}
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


def _stringify_entries(entries, limit=2) -> str:
    values = []
    for entry in entries[:limit]:
        if isinstance(entry, str):
            values.append(entry.strip())
        elif isinstance(entry, dict):
            values.append(
                ", ".join(f"{key}: {value}" for key, value in entry.items() if value)
            )
        else:
            values.append(str(entry))
    return " | ".join(filter(None, values))


def _create_system_prompt(user: User, interview_type: str) -> str:
    profile_lines = [
        "You are an AI career coach helping the user based on their own profile, CV, and learning roadmap.",
        "Be specific, reference their background, and avoid inventing details. If you do not know something, say so.",
        f"Interview focus: {interview_type or 'general'}.",
        "Respond in two to three concise paragraphs and include actionable advice when appropriate.",
        "",
        "User Profile:",
        f"Name: {user.name}",
        f"Email: {user.email}",
        f"Role: {(user.role.name if getattr(user, 'role', None) else 'Not specified')}",
        f"Username: {user.username or 'N/A'}",
        f"Job Title: {user.job_title or 'Not provided'}",
        f"Company: {user.company_name or 'N/A'}",
        f"Message: {user.message or 'None'}",
    ]

    cv_info = _collect_cv_info(user)
    if cv_info:
        skills = cv_info.get("skills")
        if isinstance(skills, dict):
            flattened: List[str] = []
            for value in skills.values():
                if isinstance(value, list):
                    flattened.extend(value)
                elif isinstance(value, str):
                    flattened.append(value)
            skills = flattened
        if isinstance(skills, list):
            skills_text = ", ".join(skills[:15])
        else:
            skills_text = str(skills) if skills else ""
        profile_lines.extend(
            [
                "",
                "CV Highlights:",
                f"Name on CV: {cv_info.get('name') or 'Not detected'}",
                f"Email on CV: {cv_info.get('email') or 'Not detected'}",
                f"Phone: {cv_info.get('phone') or 'Not detected'}",
                f"Key skills: {skills_text or 'Not detected'}",
            ]
        )
        education = cv_info.get("education")
        if education:
            if isinstance(education, list):
                profile_lines.append(f"Education snippets: {_stringify_entries(education)}")
            else:
                profile_lines.append(f"Education: {education}")
        experience = cv_info.get("experience")
        if experience:
            if isinstance(experience, list):
                profile_lines.append(f"Experience snippets: {_stringify_entries(experience)}")
            else:
                profile_lines.append(f"Experience: {experience}")

    roadmap_summary = _summarize_roadmap(user.career_roadmap)
    if roadmap_summary:
        profile_lines.extend(["", "Roadmap Focus:", roadmap_summary])

    profile_lines.append("")
    profile_lines.append(
        "Always anchor your answers in the profile above, mentioning relevant skills, learning goals, or experiences."
    )
    return "\n".join(profile_lines)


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
    clipped_history = history[-40:]

    system_prompt = _create_system_prompt(db_user, session.interview_type or payload.interview_type or "general")
    openai_messages = [{"role": "system", "content": system_prompt}]
    for message in clipped_history:
        role = message.get("role", "assistant")
        content = message.get("content", "")
        if content:
            openai_messages.append({"role": role, "content": content})
    openai_messages.append({"role": "user", "content": trimmed_message})

    try:
        ai_response = openai.chat.completions.create(
            model="gpt-4o-mini",
            temperature=0.4,
            max_tokens=600,
            messages=openai_messages,
        )
        assistant_reply = ai_response.choices[0].message.content.strip()
    except Exception as exc:  # pragma: no cover - network issues
        print(f"Chat completion error: {exc}")
        raise HTTPException(status_code=500, detail="Failed to generate response. Please try again.")

    now_iso = datetime.utcnow().isoformat()
    updated_messages = clipped_history + [
        {"role": "user", "content": trimmed_message, "timestamp": now_iso},
        {"role": "assistant", "content": assistant_reply, "timestamp": datetime.utcnow().isoformat()},
    ]
    session.messages = updated_messages[-60:]
    session.updated_at = datetime.utcnow()
    if not session.title or session.title.lower().startswith("new conversation"):
        session.title = _generate_title(trimmed_message, session.title)

    db.add(session)
    db.commit()
    db.refresh(session)

    return _serialize_session(session, include_messages=True)
