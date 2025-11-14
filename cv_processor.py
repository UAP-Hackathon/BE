import io
import json
import re
from typing import Any, Dict, List

import PyPDF2

try:
    import openai
except ImportError:  # pragma: no cover - openai is installed in prod environment
    openai = None

from config import settings

# Try to use NLTK if available, but provide fallbacks
try:
    import nltk
    from nltk.corpus import stopwords
    from nltk.tokenize import sent_tokenize, word_tokenize

    NLTK_AVAILABLE = True
except ImportError:
    NLTK_AVAILABLE = False


class CVProcessor:
    MAX_CHARS_FOR_PARSE = 9000

    def __init__(self):
        self.openai_available = bool(getattr(settings, "apikey", None) and openai)
        if self.openai_available:
            openai.api_key = settings.apikey

    @staticmethod
    def extract_text_from_pdf(pdf_data):
        """Extract text from PDF binary data"""
        try:
            pdf_reader = PyPDF2.PdfReader(io.BytesIO(pdf_data))
            text = ""
            for page in pdf_reader.pages:
                text += page.extract_text() or ""
            return text
        except Exception as exc:  # pragma: no cover - depends on PDF payload
            print(f"Error extracting text from PDF: {exc}")
            return None

    @staticmethod
    def generate_summary(text, num_sentences=5):
        """Generate a summary of the given text using classic extractive scoring"""
        if not text:
            return "Could not extract text from the PDF."

        try:
            if NLTK_AVAILABLE:
                try:
                    sentences = sent_tokenize(text)
                except Exception:
                    sentences = [s.strip() for s in re.split(r"[.!?]+", text) if s.strip()]
            else:
                sentences = [s.strip() for s in re.split(r"[.!?]+", text) if s.strip()]

            if len(sentences) <= num_sentences:
                return " ".join(sentences)

            if NLTK_AVAILABLE:
                try:
                    stop_words = set(stopwords.words("english"))
                    word_tokens = word_tokenize(text.lower())
                    filtered_words = [
                        word for word in word_tokens if word.isalnum() and word not in stop_words
                    ]
                except Exception:
                    filtered_words = re.findall(r"\b\w+\b", text.lower())
            else:
                common_stopwords = {
                    "a",
                    "an",
                    "the",
                    "and",
                    "or",
                    "but",
                    "is",
                    "are",
                    "was",
                    "were",
                    "be",
                    "been",
                    "being",
                    "in",
                    "on",
                    "at",
                    "to",
                    "for",
                    "with",
                    "by",
                    "about",
                    "of",
                }
                word_tokens = re.findall(r"\b\w+\b", text.lower())
                filtered_words = [word for word in word_tokens if word.isalnum() and word not in common_stopwords]

            word_freq: Dict[str, int] = {}
            for word in filtered_words:
                word_freq[word] = word_freq.get(word, 0) + 1

            sentence_scores: Dict[int, int] = {}
            for idx, sentence in enumerate(sentences):
                if NLTK_AVAILABLE:
                    try:
                        sentence_words = word_tokenize(sentence.lower())
                    except Exception:
                        sentence_words = re.findall(r"\b\w+\b", sentence.lower())
                else:
                    sentence_words = re.findall(r"\b\w+\b", sentence.lower())

                sentence_scores[idx] = sum(word_freq.get(word, 0) for word in sentence_words)

            top_indices = sorted(sentence_scores, key=sentence_scores.get, reverse=True)[:num_sentences]
            top_indices.sort()
            return " ".join(sentences[i] for i in top_indices)
        except Exception as exc:  # pragma: no cover - defensive fallback
            print(f"Error generating summary: {exc}")
            return "Error generating summary."

    def extract_key_info(self, text: str) -> Dict[str, Any]:
        """Extract structured information from CV text using OpenAI with heuristic fallback."""
        if not text:
            return {}

        if self.openai_available:
            ai_payload = self._extract_with_openai(text)
            if ai_payload:
                return ai_payload

        fallback = self._rule_based_sections(text)
        return self._normalize_ai_payload(fallback)

    def _extract_with_openai(self, text: str) -> Dict[str, Any]:
        trimmed_text = re.sub(r"\s+", " ", text).strip()
        if len(trimmed_text) > self.MAX_CHARS_FOR_PARSE:
            trimmed_text = trimmed_text[: self.MAX_CHARS_FOR_PARSE]

        prompt = f"""
You are an expert resume parser. Clean the provided resume text and return a well-structured JSON payload.

The JSON MUST follow this exact shape:
{{
  "name": string | null,
  "email": string | null,
  "phone": string | null,
  "headline": string | null,
  "location": string | null,
  "summary": string | null,
  "skills": {{
      "programming_languages": [string],
      "frameworks_and_libraries": [string],
      "tools_and_platforms": [string],
      "soft_skills": [string]
  }},
  "experience": [
      {{
          "role": string | null,
          "company": string | null,
          "period": string | null,
          "location": string | null,
          "achievements": [string]
      }}
  ],
  "education": [
      {{
          "institution": string | null,
          "degree": string | null,
          "period": string | null,
          "details": string | null
      }}
  ],
  "projects": [
      {{
          "name": string | null,
          "description": string | null,
          "technologies": [string],
          "impact": string | null
      }}
  ],
  "certifications": [
      {{
          "name": string | null,
          "issuer": string | null,
          "year": string | null
      }}
  ]
}}

Only return strict JSON. Do not wrap the response in code fences. Resume text:
\"\"\"{trimmed_text}\"\"\"
"""

        try:
            response = openai.chat.completions.create(
                model="gpt-4o-mini",
                temperature=0.15,
                max_tokens=1400,
                messages=[
                    {
                        "role": "system",
                        "content": "You are an API that extracts structured data from resumes and always responds with terse JSON.",
                    },
                    {"role": "user", "content": prompt},
                ],
            )

            raw_content = response.choices[0].message.content.strip()
            json_blob = self._extract_json_block(raw_content)
            parsed = json.loads(json_blob)
            return self._normalize_ai_payload(parsed)
        except Exception as exc:  # pragma: no cover - API/network failure
            print(f"Error extracting CV info via OpenAI: {exc}")
            return {}

    @staticmethod
    def _extract_json_block(content: str) -> str:
        if content.startswith("{") and content.endswith("}"):
            return content

        if "```" in content:
            parts = content.split("```")
            for part in parts:
                part = part.strip()
                if part.startswith("{") and part.endswith("}"):
                    return part

        start = content.find("{")
        end = content.rfind("}")
        if start != -1 and end != -1:
            return content[start : end + 1]

        raise ValueError("No JSON object found in OpenAI response")

    def _normalize_ai_payload(self, data: Dict[str, Any]) -> Dict[str, Any]:
        def _listify(value: Any) -> List[str]:
            if isinstance(value, list):
                return [str(item).strip() for item in value if str(item).strip()]
            if value:
                return [str(value).strip()]
            return []

        normalized: Dict[str, Any] = {
            "name": data.get("name") or data.get("full_name"),
            "email": data.get("email"),
            "phone": data.get("phone"),
            "headline": data.get("headline") or (data.get("basic_info", {}) or {}).get("headline"),
            "location": data.get("location") or (data.get("basic_info", {}) or {}).get("location"),
            "summary": data.get("summary"),
            "skills": {
                "programming_languages": [],
                "frameworks_and_libraries": [],
                "tools_and_platforms": [],
                "soft_skills": [],
            },
            "experience": [],
            "education": [],
            "projects": [],
            "certifications": [],
        }

        skills_block = data.get("skills")
        if isinstance(skills_block, dict):
            normalized["skills"]["programming_languages"] = _listify(
                skills_block.get("programming_languages")
                or skills_block.get("languages")
                or skills_block.get("coding_languages")
            )
            normalized["skills"]["frameworks_and_libraries"] = _listify(
                skills_block.get("frameworks_and_libraries") or skills_block.get("frameworks")
            )
            normalized["skills"]["tools_and_platforms"] = _listify(
                skills_block.get("tools_and_platforms")
                or skills_block.get("technologies")
                or skills_block.get("platforms")
            )
            normalized["skills"]["soft_skills"] = _listify(
                skills_block.get("soft_skills") or skills_block.get("soft")
            )
        elif isinstance(skills_block, list):
            normalized["skills"]["programming_languages"] = _listify(skills_block)

        exp_block = data.get("experience") or []
        if isinstance(exp_block, list):
            for entry in exp_block:
                if isinstance(entry, dict):
                    normalized["experience"].append(
                        {
                            "role": entry.get("role") or entry.get("title"),
                            "company": entry.get("company"),
                            "period": entry.get("period") or entry.get("duration"),
                            "location": entry.get("location"),
                            "achievements": _listify(entry.get("achievements") or entry.get("details")),
                        }
                    )
                elif entry:
                    normalized["experience"].append(
                        {
                            "role": str(entry)[:80],
                            "company": None,
                            "period": None,
                            "location": None,
                            "achievements": [str(entry)],
                        }
                    )

        edu_block = data.get("education") or []
        if isinstance(edu_block, list):
            for entry in edu_block:
                if isinstance(entry, dict):
                    normalized["education"].append(
                        {
                            "institution": entry.get("institution") or entry.get("school"),
                            "degree": entry.get("degree"),
                            "period": entry.get("period") or entry.get("duration"),
                            "details": entry.get("details"),
                        }
                    )
                elif entry:
                    normalized["education"].append(
                        {
                            "institution": str(entry),
                            "degree": None,
                            "period": None,
                            "details": None,
                        }
                    )

        projects_block = data.get("projects") or []
        if isinstance(projects_block, list):
            for entry in projects_block:
                if isinstance(entry, dict):
                    normalized["projects"].append(
                        {
                            "name": entry.get("name"),
                            "description": entry.get("description"),
                            "technologies": _listify(entry.get("technologies")),
                            "impact": entry.get("impact"),
                        }
                    )
                elif entry:
                    normalized["projects"].append(
                        {
                            "name": str(entry)[:60],
                            "description": str(entry),
                            "technologies": [],
                            "impact": None,
                        }
                    )

        certs_block = data.get("certifications") or []
        if isinstance(certs_block, list):
            for entry in certs_block:
                if isinstance(entry, dict):
                    normalized["certifications"].append(
                        {
                            "name": entry.get("name"),
                            "issuer": entry.get("issuer"),
                            "year": entry.get("year"),
                        }
                    )
                elif entry:
                    normalized["certifications"].append(
                        {
                            "name": str(entry),
                            "issuer": None,
                            "year": None,
                        }
                    )

        normalized["basic_info"] = {
            "full_name": normalized["name"],
            "headline": normalized["headline"],
            "location": normalized["location"],
            "email": normalized["email"],
            "phone": normalized["phone"],
        }

        normalized["skills_flat"] = sum(normalized["skills"].values(), [])
        return normalized

    def _rule_based_sections(self, text: str) -> Dict[str, Any]:
        info = {
            "name": None,
            "email": None,
            "phone": None,
            "skills": [],
            "education": [],
            "experience": [],
            "projects": [],
            "certifications": [],
        }

        lines = text.split("\n")

        for i, line in enumerate(lines):
            line = line.strip()
            if not line:
                continue

            if "@" in line and "." in line and not info["email"]:
                for word in line.split():
                    if "@" in word and "." in word:
                        info["email"] = word
                        break

            if any(c.isdigit() for c in line) and not info["phone"]:
                digits = "".join(c for c in line if c.isdigit())
                if len(digits) >= 10:
                    info["phone"] = line

            if "SKILLS" in line.upper() or "TECHNICAL SKILLS" in line.upper():
                j = i + 1
                while j < len(lines) and j < i + 10:
                    candidate = lines[j].strip()
                    if candidate and not any(
                        header in candidate.upper() for header in ["EDUCATION", "EXPERIENCE", "WORK"]
                    ):
                        info["skills"].extend([s.strip() for s in candidate.split(",") if s.strip()])
                    else:
                        break
                    j += 1

            if "EDUCATION" in line.upper():
                j = i + 1
                current_edu = ""
                while j < len(lines) and j < i + 15:
                    candidate = lines[j].strip()
                    if candidate and not any(
                        header in candidate.upper() for header in ["SKILLS", "EXPERIENCE", "WORK"]
                    ):
                        current_edu += candidate + " "
                    else:
                        if current_edu:
                            info["education"].append(current_edu.strip())
                            current_edu = ""
                        break
                    j += 1
                if current_edu:
                    info["education"].append(current_edu.strip())

            if "EXPERIENCE" in line.upper() or "WORK EXPERIENCE" in line.upper():
                j = i + 1
                current_exp = ""
                while j < len(lines) and j < i + 20:
                    candidate = lines[j].strip()
                    if candidate and not any(
                        header in candidate.upper() for header in ["SKILLS", "EDUCATION"]
                    ):
                        current_exp += candidate + " "
                    else:
                        if current_exp:
                            info["experience"].append(current_exp.strip())
                            current_exp = ""
                        break
                    j += 1
                if current_exp:
                    info["experience"].append(current_exp.strip())

        if lines and lines[0].strip():
            info["name"] = lines[0].strip()

        return info
