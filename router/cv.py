import json
import random
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from cv_builder import choose_template, load_template_content, render_template_html
from cv_processor import CVProcessor
from database import get_db
from dependencies import get_user_from_session
from models import User
from openai_utils import ResumeContentGenerator, CVGenerator

router = APIRouter(
    prefix="/api/cv",
    tags=["cv"],
    responses={404: {"description": "Route not found"}},
)

CV_HISTORY_DIR = Path(__file__).resolve().parents[1] / "cv_history_store"
CV_HISTORY_DIR.mkdir(parents=True, exist_ok=True)

class AutoCVRequest(BaseModel):
    force_template_id: Optional[str] = None
    exclude_template_ids: List[str] = Field(default_factory=list)


class KeyValue(BaseModel):
    label: Optional[str] = None
    value: Optional[str] = None


class ContactItem(BaseModel):
    label: Optional[str] = None
    value: Optional[str] = None
    display: Optional[str] = None
    icon: Optional[str] = None


class SkillGroup(BaseModel):
    label: Optional[str] = None
    items: List[str] = Field(default_factory=list)


class TimelineEntry(BaseModel):
    period: Optional[str] = None
    title: Optional[str] = None
    company: Optional[str] = None
    location: Optional[str] = None
    highlights: List[str] = Field(default_factory=list)


class EducationEntry(BaseModel):
    period: Optional[str] = None
    institution: Optional[str] = None
    degree: Optional[str] = None
    details: List[str] = Field(default_factory=list)


class CustomCVRequest(BaseModel):
    full_name: str
    job_title: Optional[str] = None
    summary: Optional[str] = None
    personal_details: List[KeyValue] = Field(default_factory=list)
    contact_items: List[ContactItem] = Field(default_factory=list)
    specializations: List[str] = Field(default_factory=list)
    interests: List[str] = Field(default_factory=list)
    interests_detailed: List[str] = Field(default_factory=list)
    skills: List[SkillGroup] = Field(default_factory=list)
    experience: List[TimelineEntry] = Field(default_factory=list)
    education: List[EducationEntry] = Field(default_factory=list)
    force_template_id: Optional[str] = None
    exclude_template_ids: List[str] = Field(default_factory=list)


class SuggestionRequest(BaseModel):
    full_name: str
    job_title: Optional[str] = None
    summary_hint: Optional[str] = None
    goals: Optional[str] = None
    strengths: Optional[str] = None
    experience_notes: List[str] = Field(default_factory=list)
    education_notes: List[str] = Field(default_factory=list)
    skills_notes: List[str] = Field(default_factory=list)
    interests: List[str] = Field(default_factory=list)
    github: Optional[str] = None
    linkedin: Optional[str] = None


class AutoCVResponse(BaseModel):
    template_id: str
    template_name: str
    html: str
    sections: Dict[str, Any]
    history_entry: Optional[Dict[str, Any]] = None


class CVHistorySummary(BaseModel):
    id: str
    saved_at: str
    title: Optional[str] = None


class CVHistoryEntry(BaseModel):
    id: str
    saved_at: str
    title: Optional[str] = None
    html: str
    sections: Dict[str, Any]


class CorrectionRequest(BaseModel):
    field_name: str
    text: str


def _collect_profile_payload(user: User) -> Dict[str, any]:
    payload = {
        "name": user.name,
        "job_title": user.job_title or user.message,
        "email": user.email,
        "phone": user.contact,
        "location": user.company_name or "",
        "username": user.username,
        "message": user.message,
        "skills": [],
        "experience": [],
        "education": [],
        "personal_details": [],
        "summary": user.message,
        "interests": [],
    }

    cv_info = {}
    if user.cv:
        processor = CVProcessor()
        cv_text = processor.extract_text_from_pdf(user.cv)
        if cv_text:
            cv_info = processor.extract_key_info(cv_text) or {}

    payload["cv_info"] = cv_info

    if isinstance(cv_info.get("skills"), list):
        payload["skills"] = cv_info.get("skills")
    elif cv_info.get("skills_flat"):
        payload["skills"] = cv_info.get("skills_flat")

    if cv_info.get("experience"):
        payload["experience"] = cv_info["experience"]
    if cv_info.get("education"):
        payload["education"] = cv_info["education"]

    if user.career_roadmap:
        payload["career_roadmap"] = user.career_roadmap

    personal = []
    if user.company_name:
        personal.append({"label": "Current Company", "value": user.company_name})
    if user.contact:
        personal.append({"label": "Phone", "value": user.contact})
    if user.job_title:
        personal.append({"label": "Role", "value": user.job_title})
    payload["personal_details"] = personal

    return payload


@router.post("/auto-generate", response_model=AutoCVResponse)
async def auto_generate_cv(
    request: AutoCVRequest,
    user_data: Dict[str, any] = Depends(get_user_from_session),
    db: Session = Depends(get_db),
):
    user_id = user_data["id"] if isinstance(user_data, dict) else user_data.id
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    profile_payload = _collect_profile_payload(user)
    generated_doc = ResumeContentGenerator.generate_full_document(profile_payload)
    if generated_doc and generated_doc.get("html"):
        sections = generated_doc.get("sections") or {}
        sections.setdefault("full_name", user.name)
        sections.setdefault("job_title", user.job_title or "Professional")
        history_entry = _save_cv_history(user_id, generated_doc["html"], sections)
        return {
            "template_id": "openai-freeform",
            "template_name": "AI Professional CV",
            "html": generated_doc["html"],
            "sections": sections,
            "history_entry": history_entry,
        }

    sections = ResumeContentGenerator.generate_sections(profile_payload)
    sections["full_name"] = user.name
    sections["job_title"] = user.job_title or sections.get("job_title") or "Professional"

    contact_items = sections.get("contact_items") or []
    if not contact_items:
        contact_items = []
    if user.email and not any(item.get("value") == user.email for item in contact_items):
        contact_items.append({"label": "Email", "value": user.email, "icon": "fa-solid fa-at"})
    if user.contact and not any(user.contact in (item.get("value") or "") for item in contact_items):
        contact_items.append({"label": "Phone", "value": user.contact, "icon": "fa-solid fa-phone"})
    sections["contact_items"] = contact_items

    try:
        template_meta = choose_template(
            force_id=request.force_template_id,
            exclude_ids=request.exclude_template_ids,
        )
    except ValueError:
        fallback_html = _render_basic_html(sections)
        history_entry = _save_cv_history(user_id, fallback_html, sections)
        return {
            "template_id": "basic-default",
            "template_name": "Basic Blue CV",
            "html": fallback_html,
            "sections": sections,
            "history_entry": history_entry,
        }

    template_html = load_template_content(template_meta)
    rendered = render_template_html(template_html, sections)
    history_entry = _save_cv_history(user_id, rendered, sections)

    return {
        "template_id": template_meta["id"],
        "template_name": template_meta["name"],
        "html": rendered,
        "sections": sections,
        "history_entry": history_entry,
    }


@router.post("/custom-generate", response_model=AutoCVResponse)
async def custom_generate_cv(request: CustomCVRequest):
    sections = {
        "full_name": request.full_name,
        "job_title": request.job_title,
        "summary": request.summary,
        "personal_details": [detail.model_dump() for detail in request.personal_details],
        "contact_items": [item.model_dump() for item in request.contact_items],
        "specializations": request.specializations,
        "interests": request.interests,
        "interests_detailed": request.interests_detailed,
        "skills": [group.model_dump() for group in request.skills],
        "experience": [exp.model_dump() for exp in request.experience],
        "education": [edu.model_dump() for edu in request.education],
    }

    # Build payload for OpenAI polishing
    def _extract_contact(label_match: str) -> Optional[str]:
        for item in sections["contact_items"]:
            label = (item.get("label") or "").lower()
            if label_match in label:
                return item.get("value") or item.get("display")
        return None

    ai_payload = {
        "full_name": request.full_name,
        "job_title": request.job_title,
        "summary": request.summary,
        "personal_details": sections["personal_details"],
        "contact_items": sections["contact_items"],
        "specializations": request.specializations,
        "interests": request.interests,
        "interests_detailed": request.interests_detailed,
        "skills": {group.label or f"Group {idx+1}": group.items for idx, group in enumerate(request.skills)}
        if request.skills
        else [],
        "experience": [exp.model_dump() for exp in request.experience],
        "education": [edu.model_dump() for edu in request.education],
        "email": _extract_contact("email"),
        "phone": _extract_contact("phone"),
        "location": _extract_contact("location"),
    }

    try:
        polished = ResumeContentGenerator.generate_sections(ai_payload)
        if polished:
            for key in [
                "summary",
                "personal_details",
                "specializations",
                "interests",
                "interests_detailed",
                "contact_items",
                "skills",
                "experience",
                "education",
            ]:
                if polished.get(key):
                    sections[key] = polished[key]
    except Exception:
        # ResumeContentGenerator already logs; continue with base sections
        pass

    try:
        template_meta = choose_template(
            force_id=request.force_template_id,
            exclude_ids=request.exclude_template_ids,
        )
        template_html = load_template_content(template_meta)
        rendered = render_template_html(template_html, sections)
        return {
            "template_id": template_meta["id"],
            "template_name": template_meta["name"],
            "html": rendered,
            "sections": sections,
        }
    except (ValueError, FileNotFoundError) as exc:
        fallback_html = _render_basic_html(sections)
        return {
            "template_id": "basic-default",
            "template_name": f"Fallback CV ({exc})",
            "html": fallback_html,
            "sections": sections,
        }


@router.post("/correct-text")
async def correct_cv_text(request: CorrectionRequest):
    corrected = CVGenerator.correct_text(request.field_name, request.text)
    if corrected is None:
        raise HTTPException(status_code=500, detail="Failed to correct text. Please try again.")
    return {"corrected_text": corrected}


def _history_dir(user_id: int) -> Path:
    path = CV_HISTORY_DIR / str(user_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _load_history_index(user_id: int) -> List[Dict[str, Any]]:
    index_path = _history_dir(user_id) / "index.json"
    if not index_path.exists():
        return []
    try:
        return json.loads(index_path.read_text(encoding="utf-8"))
    except Exception:
        return []


def _write_history_index(user_id: int, entries: List[Dict[str, Any]]) -> None:
    index_path = _history_dir(user_id) / "index.json"
    index_path.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")


def _save_cv_history(user_id: int, html: str, sections: Dict[str, Any]) -> Dict[str, Any]:
    saved_at = datetime.utcnow().isoformat()
    entry_id = uuid4().hex
    entry_data = {
        "id": entry_id,
        "saved_at": saved_at,
        "title": sections.get("job_title") or sections.get("full_name"),
        "html": html,
        "sections": sections,
    }
    entry_path = _history_dir(user_id) / f"{entry_id}.json"
    entry_path.write_text(json.dumps(entry_data, ensure_ascii=False), encoding="utf-8")

    existing = _load_history_index(user_id)
    filtered = [item for item in existing if item.get("id") != entry_id]
    filtered.insert(0, {"id": entry_id, "saved_at": saved_at, "title": entry_data.get("title")})
    filtered = filtered[:20]
    _write_history_index(user_id, filtered)
    return filtered[0]


def _read_history_entry(user_id: int, entry_id: str) -> Dict[str, Any]:
    entry_path = _history_dir(user_id) / f"{entry_id}.json"
    if not entry_path.exists():
        raise HTTPException(status_code=404, detail="History entry not found")
    try:
        return json.loads(entry_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Unable to read history entry: {exc}") from exc


def _render_basic_html(sections: Dict[str, Any]) -> str:
    def render_contact():
        items = sections.get("contact_items") or []
        rows = ""
        for item in items[:4]:
            value = item.get("value") or item.get("display")
            label = item.get("label")
            if not value:
                continue
            rows += f'<div class="contact-row"><span class="label">{label or ""}</span><span class="value">{value}</span></div>'
        return rows or '<div class="contact-row"><span class="value">Contact details forthcoming</span></div>'

    def render_list(entries: List[str], label: str):
        if not entries:
            return f'<p class="muted">No {label} provided.</p>'
        return "<ul>" + "".join(f"<li>{entry}</li>" for entry in entries) + "</ul>"

    def render_timeline(entries, empty_msg):
        if not entries:
            return f'<p class="muted">{empty_msg}</p>'
        blocks = []
        for entry in entries:
            title = entry.get("title") or entry.get("degree") or ""
            company = entry.get("company") or entry.get("institution") or ""
            period = entry.get("period") or ""
            highlights = entry.get("highlights") or entry.get("details") or []
            hl = "".join(f"<li>{point}</li>" for point in highlights)
            blocks.append(
                f"""
                <div class="entry">
                    <div class="entry-header">
                        <div>
                            <h4>{title}</h4>
                            <p>{company}</p>
                        </div>
                        <span class="period">{period}</span>
                    </div>
                    <ul>{hl}</ul>
                </div>
                """
            )
        return "".join(blocks)

    summary = sections.get("summary") or "Professional summary will appear here."
    specializations = sections.get("specializations") or []
    interests = sections.get("interests") or []
    skills = sections.get("skills") or []
    experience = sections.get("experience") or []
    education = sections.get("education") or []

    skills_html = ""
    if skills:
        groups = []
        for group in skills:
            label = group.get("label")
            items = ", ".join(group.get("items") or [])
            groups.append(f"<div class='skill-group'><span>{label}</span><p>{items}</p></div>")
        skills_html = "".join(groups)
    else:
        skills_html = "<p class='muted'>Skills will populate automatically.</p>"

    return f"""
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{sections.get('full_name') or 'Professional CV'}</title>
  <style>
    body {{ font-family: 'Inter', 'Helvetica', Arial, sans-serif; margin:0; padding:0; background:#e8eef7; color:#0f172a; }}
    .wrapper {{ max-width:900px; margin:40px auto; background:#fff; border-radius:32px; overflow:hidden; box-shadow:0 20px 60px rgba(15,23,42,0.15); }}
    header {{ background:#0f3d91; color:#fff; padding:48px; }}
    header h1 {{ margin:0; font-size:36px; }}
    header p {{ margin:6px 0 0; color:#cbd5f5; }}
    section {{ padding:32px 48px; border-top:1px solid #e2e8f0; }}
    section h3 {{ margin:0 0 16px; text-transform:uppercase; letter-spacing:0.2em; font-size:12px; color:#64748b; }}
    .contact-row {{ display:flex; justify-content:space-between; margin-bottom:8px; font-size:14px; }}
    .contact-row .label {{ color:#475569; }}
    .contact-row .value {{ font-weight:600; color:#0f172a; }}
    .muted {{ color:#94a3b8; font-size:14px; }}
    ul {{ margin:0; padding-left:18px; color:#0f172a; }}
    .entry {{ margin-bottom:20px; }}
    .entry-header {{ display:flex; justify-content:space-between; align-items:flex-start; }}
    .entry-header h4 {{ margin:0; font-size:16px; }}
    .entry-header p {{ margin:2px 0 0; color:#475569; }}
    .entry-header .period {{ font-size:12px; color:#64748b; }}
    .skill-group {{ padding:12px; border:1px solid #e2e8f0; border-radius:16px; margin-bottom:12px; background:#f8fafc; }}
    .skill-group span {{ display:block; font-weight:600; font-size:13px; color:#0f3d91; }}
    .skill-group p {{ margin:6px 0 0; font-size:14px; color:#1e293b; }}
  </style>
</head>
<body>
  <div class="wrapper">
    <header>
      <h1>{sections.get('full_name') or 'Professional Candidate'}</h1>
      <p>{sections.get('job_title') or 'Career Professional'}</p>
    </header>
    <section>
      <h3>Summary</h3>
      <p>{summary}</p>
    </section>
    <section>
      <h3>Contact</h3>
      {render_contact()}
    </section>
    <section>
      <h3>Skills</h3>
      {skills_html}
    </section>
    <section>
      <h3>Experience</h3>
      {render_timeline(experience, "Experience information will appear here.")}
    </section>
    <section>
      <h3>Education</h3>
      {render_timeline(education, "Education history will appear here.")}
    </section>
    <section>
      <h3>Specializations</h3>
      {render_list(specializations, "specializations")}
    </section>
    <section>
      <h3>Interests</h3>
      {render_list(interests, "interests")}
    </section>
  </div>
</body>
</html>
"""


@router.get("/history", response_model=List[CVHistorySummary])
async def list_cv_history(
    user_data: Dict[str, any] = Depends(get_user_from_session),
):
    user_id = user_data["id"] if isinstance(user_data, dict) else user_data.id
    return _load_history_index(user_id)


@router.get("/history/{entry_id}", response_model=CVHistoryEntry)
async def get_cv_history_entry(
    entry_id: str,
    user_data: Dict[str, any] = Depends(get_user_from_session),
):
    user_id = user_data["id"] if isinstance(user_data, dict) else user_data.id
    entry = _read_history_entry(user_id, entry_id)
    return {
        "id": entry["id"],
        "saved_at": entry["saved_at"],
        "title": entry.get("title"),
        "html": entry["html"],
        "sections": entry.get("sections") or {},
    }


@router.post("/auto-suggest")
async def auto_suggest_sections(request: SuggestionRequest):
    payload = {
        "name": request.full_name,
        "job_title": request.job_title,
        "summary": request.summary_hint,
        "goals": request.goals,
        "strengths": request.strengths,
        "experience": request.experience_notes,
        "education": request.education_notes,
        "skills": request.skills_notes,
        "interests": request.interests,
        "links": {
            "github": request.github,
            "linkedin": request.linkedin,
        },
    }

    sections = ResumeContentGenerator.generate_sections(payload)
    sections["full_name"] = request.full_name
    sections["job_title"] = request.job_title or sections.get("job_title") or "Professional"

    contact_items = sections.get("contact_items") or []
    if request.github:
        contact_items.append(
            {"label": "GitHub", "value": request.github, "icon": "fa-brands fa-github"}
        )
    if request.linkedin:
        contact_items.append(
            {"label": "LinkedIn", "value": request.linkedin, "icon": "fa-brands fa-linkedin"}
        )
    sections["contact_items"] = contact_items

    return sections
