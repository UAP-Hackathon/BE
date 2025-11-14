from __future__ import annotations

import random
from pathlib import Path
from typing import Any, Dict, List, Optional

FE_ROOT = Path(__file__).resolve().parents[1] / "FEIIUC" / "FE"
TEMPLATE_DIRS = [FE_ROOT, FE_ROOT / "cv_templates"]

PLACEHOLDERS = {
    "{{FULL_NAME}}": lambda ctx: ctx.get("full_name", ""),
    "{{FIRST_NAME}}": lambda ctx: ctx.get("first_name", ""),
    "{{LAST_NAME}}": lambda ctx: ctx.get("last_name", ""),
    "{{JOB_TITLE}}": lambda ctx: ctx.get("job_title", ""),
    "{{JOB_TITLE_UPPER}}": lambda ctx: ctx.get("job_title", "").upper(),
    "{{SUMMARY_BLOCK}}": lambda ctx: ctx.get("summary", ""),
    "{{PERSONAL_BLOCK}}": lambda ctx: ctx.get("personal_block", ""),
    "{{SPECIALIZATION_BLOCK}}": lambda ctx: ctx.get("specializations_block", ""),
    "{{INTEREST_PARAGRAPH}}": lambda ctx: ctx.get("interests_block", ""),
    "{{INTEREST_LIST}}": lambda ctx: ctx.get("interests_list_block", ""),
    "{{CONTACT_BLOCK}}": lambda ctx: ctx.get("contact_block", ""),
    "{{EXPERIENCE_BLOCK}}": lambda ctx: ctx.get("experience_block", ""),
    "{{EDUCATION_BLOCK}}": lambda ctx: ctx.get("education_block", ""),
    "{{SKILL_BLOCK}}": lambda ctx: ctx.get("skills_block", ""),
}


def discover_templates() -> List[Dict[str, Any]]:
    templates: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for base in TEMPLATE_DIRS:
        if not base.exists():
            continue
        for path in base.glob("cv*.html"):
            resolved = str(path.resolve())
            if resolved in seen:
                continue
            seen.add(resolved)
            templates.append(
                {
                    "id": resolved,
                    "path": path,
                    "name": path.stem.replace("_", " ").title(),
                }
            )
    return templates


def choose_template(force_id: Optional[str] = None, exclude_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    templates = discover_templates()
    if not templates:
        raise ValueError("No CV templates found. Add files like cv*.html inside FE/cv_templates.")

    if force_id:
        for tmpl in templates:
            if tmpl["id"] == force_id:
                return tmpl
        raise ValueError("The requested template could not be found")

    selectable = [tmpl for tmpl in templates if tmpl["id"] not in (exclude_ids or [])]
    if not selectable:
        selectable = templates

    return random.choice(selectable)


def load_template_content(meta: Dict[str, Any]) -> str:
    path = meta["path"]
    if not path.exists():
        raise FileNotFoundError(f"Template file not found: {path}")
    return path.read_text(encoding="utf-8")


def _paragraph(text: str) -> str:
    if not text:
        return ""
    return f"<p class=\"text-xs leading-relaxed text-gray-800\">{text}</p>"


def _list(items: List[str], cls: str = "text-xs text-gray-800") -> str:
    if not items:
        return ""
    spans = "<span class=\"mx-1\">•</span>".join(filter(None, items))
    return f"<p class=\"{cls}\">{spans}</p>"


def _stack(items: List[str]) -> str:
    if not items:
        return ""
    bullets = "".join(f"<div>{value}</div>" for value in items)
    return f"<div class=\"mt-3 text-xs leading-relaxed text-gray-800 space-y-1\">{bullets}</div>"


def _contact_items(blocks: List[Dict[str, str]]) -> str:
    if not blocks:
        return ""
    rows = []
    for block in blocks:
        value = block.get("display") or block.get("value")
        if not value:
            continue
        icon = block.get("icon", "fa-solid fa-circle")
        rows.append(
            f"<div class=\"flex items-center gap-2\"><span class=\"inline-flex items-center justify-center w-6 h-6 rounded-full bg-cvgreen text-white text-xs\"><i class=\"{icon}\"></i></span><span class=\"text-gray-800\">{value}</span></div>"
        )
    if not rows:
        return ""
    return "<div class=\"space-y-2 text-xs\">" + "".join(rows) + "</div>"


def _experience_block(entries: List[Dict[str, Any]]) -> str:
    if not entries:
        return ""
    blocks = []
    for entry in entries:
        period = entry.get("period") or entry.get("timeline") or ""
        title = entry.get("title") or entry.get("role") or ""
        company = entry.get("company") or entry.get("organization") or ""
        location = entry.get("location") or ""
        highlights = entry.get("highlights") or entry.get("details") or []
        if isinstance(highlights, str):
            highlights = [highlights]
        info = "".join(
            f"<p class=\"text-xs text-gray-800 leading-relaxed\">{bullet}</p>" for bullet in highlights[:3]
        )
        blocks.append(
            f"""
            <div class=\"grid grid-cols-[80px_1fr_auto] gap-4 items-start mb-6\">
              <div class=\"text-right text-xs font-semibold text-gray-700\">{period}</div>
              <div class=\"border-l border-gray-300 pl-4 space-y-1\">
                <div class=\"text-sm font-semibold\">{title}</div>
                <div class=\"text-xs uppercase tracking-wide text-gray-500\">{company} <span class=\"text-red-500\">{location}</span></div>
                {info}
              </div>
              <div></div>
            </div>
            """
        )
    return "".join(blocks)


def _education_block(entries: List[Dict[str, Any]]) -> str:
    if not entries:
        return ""
    rows = []
    for entry in entries:
        period = entry.get("period") or entry.get("timeline") or ""
        school = entry.get("institution") or entry.get("school") or ""
        degree = entry.get("degree") or entry.get("program") or ""
        details = entry.get("details")
        if isinstance(details, list):
            detail_html = "".join(f"<div>{value}</div>" for value in details[:2])
        elif details:
            detail_html = f"<div>{details}</div>"
        else:
            detail_html = ""
        rows.append(
            f"""
            <div class=\"mb-4\">
              <p class=\"text-xs font-semibold text-gray-700\">{period}</p>
              <p class=\"text-sm text-gray-900\">{school}</p>
              <p class=\"text-xs text-gray-600\">{degree}</p>
              <div class=\"text-xs text-gray-500\">{detail_html}</div>
            </div>
            """
        )
    return "".join(rows)


def _skills_block(groups: List[Dict[str, Any]]) -> str:
    if not groups:
        return ""
    chips = []
    for group in groups:
        label = group.get("label") or group.get("name")
        items = group.get("items") or group.get("values") or []
        if isinstance(items, str):
            items = [items]
        chips.append(
            f"<div class=\"mb-2\"><p class=\"text-xs uppercase tracking-wide text-gray-500\">{label}</p><p class=\"text-xs text-gray-800\">{', '.join(items[:8])}</p></div>"
        )
    return "".join(chips)


def build_placeholder_context(sections: Dict[str, Any]) -> Dict[str, Any]:
    full_name = sections.get("full_name") or ""
    parts = full_name.strip().split()
    first, last = (parts[0], " ".join(parts[1:])) if parts else ("", "")

    context = {
        "full_name": full_name,
        "first_name": first,
        "last_name": last,
        "job_title": sections.get("job_title", ""),
        "summary": sections.get("summary", ""),
        "personal_block": _personal_block(sections.get("personal_details") or []),
        "specializations_block": _list(sections.get("specializations") or []),
        "interests_block": _list(sections.get("interests") or []),
        "interests_list_block": _stack(sections.get("interests_detailed") or []),
        "contact_block": _contact_items(sections.get("contact_items") or []),
        "experience_block": _experience_block(sections.get("experience") or []),
        "education_block": _education_block(sections.get("education") or []),
        "skills_block": _skills_block(sections.get("skills") or []),
    }
    return context


def _personal_block(entries: List[Dict[str, Any]]) -> str:
    if not entries:
        return ""
    rows = []
    for entry in entries:
        label = entry.get("label")
        value = entry.get("value")
        if not value:
            continue
        if label:
            rows.append(f"<div><span class=\"font-semibold\">{label}</span>: {value}</div>")
        else:
            rows.append(f"<div>{value}</div>")
    if not rows:
        return ""
    return "<div class=\"mt-3 text-xs leading-relaxed text-gray-800 space-y-1\">" + "".join(rows) + "</div>"


def render_template_html(template_html: str, sections: Dict[str, Any]) -> str:
    context = build_placeholder_context(sections)
    rendered = template_html
    for placeholder, getter in PLACEHOLDERS.items():
        rendered = rendered.replace(placeholder, getter(context) or "")
    return rendered

