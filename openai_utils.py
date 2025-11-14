import json
from datetime import datetime
from html import escape
from typing import List, Dict, Any, Optional
from urllib.parse import quote_plus

import openai
from config import settings

# Set OpenAI API key
openai.api_key = settings.apikey

class SkillAssessment:
    @staticmethod
    def _fallback_questions(skills: List[str], num_questions: int) -> List[Dict[str, Any]]:
        """Generate deterministic questions when OpenAI is unavailable."""
        if not skills:
            skills = ["problem solving"]

        templates = []
        for idx in range(num_questions):
            skill = skills[idx % len(skills)]
            if idx % 2 == 0:
                templates.append(
                    {
                        "question": f"Which of the following best describes a core principle of {skill}?",
                        "type": "mcq",
                        "options": [
                            f"{skill} encourages writing maintainable, modular code",
                            "It eliminates the need for testing",
                            "It is only relevant to legacy systems",
                            "It focuses solely on UI polish",
                        ],
                        "correct_answer": f"{skill} encourages writing maintainable, modular code",
                        "explanation": f"A strong understanding of {skill} helps you build reliable, maintainable systems.",
                    }
                )
            else:
                templates.append(
                    {
                        "question": f"Describe a scenario where you applied {skill} to solve a problem.",
                        "type": "short_answer",
                        "sample_answer": f"I used {skill} to diagnose the issue, designed a plan, and measured success with clear metrics.",
                        "key_points": [
                            "Outline the challenge",
                            f"Explain why {skill} was chosen",
                            "Share the outcome and lessons",
                        ],
                    }
                )
        return templates

    @staticmethod
    def generate_questions(skills: List[str], num_questions: int = 5, question_type: str = "mixed") -> List[Dict[str, Any]]:
        """
        Generate skill assessment questions based on the provided skills
        
        Args:
            skills: List of skills to generate questions for
            num_questions: Number of questions to generate
            question_type: Type of questions to generate (mcq, short_answer, or mixed)
            
        Returns:
            List of question objects
        """
        if not skills:
            return []
            
        # Format skills for the prompt
        skills_text = ", ".join(skills)
        
        # Determine question type distribution
        mcq_count = 0
        short_answer_count = 0
        
        if question_type == "mcq":
            mcq_count = num_questions
        elif question_type == "short_answer":
            short_answer_count = num_questions
        else:  # mixed
            mcq_count = num_questions // 2
            short_answer_count = num_questions - mcq_count
            
        # Create the prompt for OpenAI
        prompt = f"""
        Generate a skill assessment with {num_questions} questions for a job candidate with the following skills: {skills_text}.
        
        Include {mcq_count} multiple-choice questions and {short_answer_count} short answer questions.
        
        For multiple-choice questions, provide 4 options with one correct answer.
        
        Format the response as a JSON array with the following structure:
        [
            {{
                "question": "Question text",
                "type": "mcq",
                "options": ["Option A", "Option B", "Option C", "Option D"],
                "correct_answer": "The correct option",
                "explanation": "Explanation of the correct answer"
            }},
            {{
                "question": "Short answer question text",
                "type": "short_answer",
                "sample_answer": "A sample correct answer",
                "key_points": ["Key point 1", "Key point 2", "Key point 3"]
            }}
        ]
        
        Make sure the questions are challenging but appropriate for a technical interview.
        """
        
        try:
            # Call OpenAI API
            response = openai.chat.completions.create(
                model="gpt-3.5-turbo",
                messages=[
                    {"role": "system", "content": "You are a technical interviewer creating skill assessment questions."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.7,
                max_tokens=2000
            )
            
            # Extract and parse the response
            content = response.choices[0].message.content
            
            # Find JSON content (it might be wrapped in markdown code blocks)
            json_content = content
            if "```json" in content:
                json_content = content.split("```json")[1].split("```")[0].strip()
            elif "```" in content:
                json_content = content.split("```")[1].split("```")[0].strip()
                
            # Parse JSON
            questions = json.loads(json_content)
            return questions

        except Exception as e:
            print(f"Error generating questions: {e}")
            return SkillAssessment._fallback_questions(skills, num_questions)
    
    @staticmethod
    def generate_react_ui_task(ui_type: str, difficulty: str, features: List[str], description: Optional[str] = None) -> Dict[str, Any]:
        """
        Generate a dynamic React UI development task based on the provided parameters
        
        Args:
            ui_type: Type of UI to generate (e.g., landing-page, dashboard, form)
            difficulty: Difficulty level (easy, medium, hard)
            features: List of features to include (e.g., responsive, dark-mode)
            description: Additional description or context
            
        Returns:
            Dictionary containing the UI task details
        """
        # Format features for the prompt
        features_text = ", ".join(features) if features else "none specified"
        
        # Create the prompt for OpenAI
        prompt = f"""
        Generate a detailed React UI development task for a {ui_type} with {difficulty} difficulty.
        
        The UI should include these features: {features_text}.
        {f'Additional context: {description}' if description else ''}
        
        Format the response as a JSON object with the following structure:
        {{
            "task_type": "The type of UI task",
            "title": "A catchy title for the task",
            "description": "A detailed description of what to build",
            "requirements": ["Requirement 1", "Requirement 2", ...],
            "bonus_features": ["Bonus feature 1", "Bonus feature 2", ...],
            "difficulty": "{difficulty}"
        }}
        
        Make the task challenging but appropriate for the {difficulty} difficulty level.
        Be creative and specific with the requirements.
        """
        
        try:
            # Call OpenAI API
            response = openai.chat.completions.create(
                model="gpt-3.5-turbo",
                messages=[
                    {"role": "system", "content": "You are a React developer creating UI development tasks."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.8,
                max_tokens=1000
            )
            
            # Extract and parse the response
            content = response.choices[0].message.content
            
            # Find JSON content (it might be wrapped in markdown code blocks)
            json_content = content
            if "```json" in content:
                json_content = content.split("```json")[1].split("```")[0].strip()
            elif "```" in content:
                json_content = content.split("```")[1].split("```")[0].strip()
                
            # Parse JSON
            ui_task = json.loads(json_content)
            return ui_task
            
        except Exception as e:
            print(f"Error generating UI task: {e}")
            return {
                "task_type": ui_type,
                "title": f"Build a {ui_type.title()} UI",
                "description": "Create a React component that demonstrates your UI development skills.",
                "requirements": ["Clean, reusable component structure", "Proper state management", "Responsive design"],
                "bonus_features": ["Unit tests", "Documentation"],
                "difficulty": difficulty
            }

    @staticmethod
    def evaluate_answer(question: Dict[str, Any], user_answer: str) -> Dict[str, Any]:
        """
        Evaluate a user's answer to a question
        
        Args:
            question: Question object
            user_answer: User's answer to the question
            
        Returns:
            Evaluation result
        """
        try:
            if question["type"] == "mcq":
                # For MCQs, check if the answer matches exactly
                is_correct = user_answer.strip() == question["correct_answer"].strip()
                
                return {
                    "is_correct": is_correct,
                    "correct_answer": question["correct_answer"],
                    "explanation": question["explanation"] if "explanation" in question else None
                }
            else:  # short_answer
                # For short answers, use OpenAI to evaluate
                prompt = f"""
                Question: {question["question"]}
                
                Sample correct answer: {question["sample_answer"]}
                
                Key points that should be addressed:
                {", ".join(question["key_points"])}
                
                User's answer: {user_answer}
                
                Evaluate the user's answer. Consider:
                1. Does it address the key points?
                2. Is it technically accurate?
                3. How complete is the answer?
                
                Return a JSON object with the following format:
                {{
                    "score": [A score from 0-10],
                    "feedback": "Detailed feedback on the answer",
                    "missing_points": ["Any key points that were missed"],
                    "is_correct": [true if score >= 7, false otherwise]
                }}
                """
                
                response = openai.chat.completions.create(
                    model="gpt-3.5-turbo",
                    messages=[
                        {"role": "system", "content": "You are a technical interviewer evaluating candidate responses."},
                        {"role": "user", "content": prompt}
                    ],
                    temperature=0.3,
                    max_tokens=1000
                )
                
                # Extract and parse the response
                content = response.choices[0].message.content
                
                # Find JSON content
                json_content = content
                if "```json" in content:
                    json_content = content.split("```json")[1].split("```")[0].strip()
                elif "```" in content:
                    json_content = content.split("```")[1].split("```")[0].strip()
                    
                # Parse JSON
                evaluation = json.loads(json_content)
                return evaluation
                
        except Exception as e:
            print(f"Error evaluating answer: {e}")
            return {
                "is_correct": False,
                "error": str(e),
                "score": 0,
                "feedback": "There was an error evaluating your answer."
            }


class CVGenerator:
    """Helper class for generating CV HTML and correcting free-form text."""

    @staticmethod
    def generate_cv_html(data: Dict[str, Any]) -> Optional[str]:
        """Generate styled CV HTML content using OpenAI."""
        prompt = f"""
        Create a professional CV/resume with the following information:
        
        Name: {data.get('full_name', '')}
        Email: {data.get('email', '')}
        Phone: {data.get('phone', '')}
        Location: {data.get('location', '')}
        Job Title: {data.get('job_title', '')}
        Professional Summary: {data.get('summary', '')}
        
        Skills: {data.get('skills', '')}
        Work Experience: {data.get('experience', '')}
        Education: {data.get('education', '')}
        Languages: {data.get('languages', '')}
        Certifications: {data.get('certifications', '')}
        
        Style: {data.get('style', 'modern')} (modern, traditional, creative)
        Color Scheme: {data.get('color', 'purple')}
        
        Format the CV in a clean, professional way with appropriate sections, semantic HTML, and inline CSS that looks polished.
        Return only valid HTML content that can be rendered directly.
        """

        try:
            response = openai.chat.completions.create(
                model="gpt-3.5-turbo",
                messages=[
                    {
                        "role": "system",
                        "content": "You are a professional CV/resume designer. Create beautiful, well-formatted CVs in HTML format with inline CSS.",
                    },
                    {"role": "user", "content": prompt},
                ],
                temperature=0.7,
                max_tokens=2000,
            )

            content = response.choices[0].message.content
            html_content = content
            if "```html" in content:
                html_content = content.split("```html")[1].split("```")[0].strip()
            elif "```" in content:
                html_content = content.split("```")[1].split("```")[0].strip()

            cleaned = (html_content or "").strip()
            return cleaned or CVGenerator._generate_fallback_html(data)
        except Exception as exc:
            print(f"Error generating CV content: {exc}")
            return CVGenerator._generate_fallback_html(data)

    @staticmethod
    def _generate_list_items(raw_value: Optional[str]) -> List[str]:
        """Convert comma/newline separated text into clean bullet items."""
        if not raw_value:
            return []

        cleaned_items: List[str] = []
        for line in raw_value.replace("\r", "").split("\n"):
            line = line.strip(" •-\t")
            if not line:
                continue
            if "," in line:
                for chunk in line.split(","):
                    chunk = chunk.strip(" •-\t")
                    if chunk:
                        cleaned_items.append(escape(chunk))
            else:
                cleaned_items.append(escape(line))
        return cleaned_items

    @staticmethod
    def _generate_paragraph(raw_value: Optional[str]) -> str:
        if not raw_value:
            return ""
        parts = [
            f"<p style=\"margin:0 0 6px 0;color:#4B5563;font-size:14px;line-height:1.5;\">{escape(part.strip())}</p>"
            for part in raw_value.replace("\r", "").split("\n")
            if part.strip()
        ]
        return "".join(parts)

    @staticmethod
    def _generate_section(title: str, content: str, accent: str) -> str:
        if not content:
            return ""
        return f"""
            <section style="margin-bottom:18px;">
                <h3 style="margin:0 0 10px 0;color:{accent};font-size:16px;text-transform:uppercase;letter-spacing:0.08em;">
                    {escape(title)}
                </h3>
                {content}
            </section>
        """

    @staticmethod
    def _generate_fallback_html(data: Dict[str, Any]) -> str:
        """Return a deterministic HTML CV when OpenAI is unavailable."""
        color_map = {
            "purple": "#6B21A8",
            "blue": "#2563EB",
            "green": "#059669",
            "red": "#DC2626",
            "gray": "#4B5563",
        }
        accent = color_map.get(data.get("color", "purple"), color_map["purple"])

        list_sections = [
            ("Skills", data.get("skills")),
            ("Experience", data.get("experience")),
            ("Education", data.get("education")),
            ("Languages", data.get("languages")),
            ("Certifications", data.get("certifications")),
        ]

        rendered_sections: List[str] = []

        summary_html = CVGenerator._generate_paragraph(data.get("summary"))
        if summary_html:
            rendered_sections.append(
                CVGenerator._generate_section("Professional Summary", summary_html, accent)
            )

        for title, value in list_sections:
            items = CVGenerator._generate_list_items(value)
            if not items:
                continue
            bullets = "".join(
                f"<li style=\"margin-bottom:6px;\">{item}</li>" for item in items
            )
            section_html = f"""
                <ul style="margin:0;padding-left:20px;color:#374151;font-size:14px;line-height:1.5;">
                    {bullets}
                </ul>
            """
            rendered_sections.append(CVGenerator._generate_section(title, section_html, accent))

        sections_html = "".join(rendered_sections)

        return f"""
        <div style="font-family:'Inter','Segoe UI',sans-serif;background:#F9FAFB;padding:32px;">
            <div style="max-width:800px;margin:0 auto;background:#fff;border-radius:20px;overflow:hidden;box-shadow:0 15px 40px rgba(15,23,42,0.08);">
                <div style="background:{accent};color:#fff;padding:32px;">
                    <h1 style="margin:0;font-size:32px;">{escape(data.get('full_name') or 'Your Name')}</h1>
                    <p style="margin:6px 0 0 0;font-size:18px;color:rgba(255,255,255,0.85);">
                        {escape(data.get('job_title') or 'Professional')}
                    </p>
                    <div style="margin-top:18px;font-size:14px;line-height:1.6;color:rgba(255,255,255,0.9);">
                        <span style="display:inline-block;margin-right:18px;">{escape(data.get('email') or '')}</span>
                        <span style="display:inline-block;margin-right:18px;">{escape(data.get('phone') or '')}</span>
                        <span style="display:inline-block;">{escape(data.get('location') or '')}</span>
                    </div>
                </div>
                <div style="padding:28px;">
                    {sections_html}
                </div>
            </div>
        </div>
        """.strip()

    @staticmethod
    def correct_text(field_name: str, text: str) -> Optional[str]:
        """Return a corrected variant of the provided text suitable for CV sections."""
        if not text:
            return text

        prompt = f"""Check and correct the following text for a CV/resume, fixing spelling and grammar while maintaining the professional tone.
This text belongs to the '{field_name}' section. Return only the corrected text:

{text}
"""

        try:
            response = openai.chat.completions.create(
                model="gpt-3.5-turbo",
                messages=[
                    {
                        "role": "system",
                        "content": "You are a helpful assistant that proofreads CV/resume content and returns corrected text only.",
                    },
                    {"role": "user", "content": prompt},
                ],
                temperature=0.3,
                max_tokens=500,
            )

            return response.choices[0].message.content.strip()
        except Exception as exc:
            print(f"Error correcting text: {exc}")
            return text


class JobRecommender:
    """Provide external job lead suggestions leveraging OpenAI."""

    @staticmethod
    def suggest_jobs(
        skills: List[str],
        desired_role: Optional[str] = None,
        location: Optional[str] = None,
        missing_skills: Optional[List[str]] = None,
        num_suggestions: int = 5,
    ) -> List[Dict[str, Any]]:
        skills = [skill for skill in (skills or []) if skill]
        missing_skills = [skill for skill in (missing_skills or []) if skill]

        if not skills and not desired_role:
            return JobRecommender._fallback_suggestions(desired_role, location, skills)

        prompt = f"""
You are a Bangladeshi tech career coach. Suggest {num_suggestions} current job opportunities from LinkedIn, BD Jobs, or Glassdoor for a candidate.

Candidate profile:
- Target role: {desired_role or 'Full-stack / software engineer'}
- Location preference: {location or 'Bangladesh'}
- Core skills: {', '.join(skills) if skills else 'Generalist developer'}
- Skill gaps to improve: {', '.join(missing_skills) if missing_skills else 'None provided'}

Return a JSON array with objects using this schema:
[
  {{
    "title": "Role title",
    "company": "Company name or descriptor",
    "source": "LinkedIn" | "BD Jobs" | "Glassdoor",
    "url": "Direct job URL or a precise search URL",
    "summary": "Why this opportunity fits the candidate",
    "key_skills": ["skill1", "skill2", "skill3"]
  }}
]

Keep the summaries concise (max 2 sentences) and highlight how the role connects to the candidate's strengths or missing skills.
"""

        try:
            response = openai.chat.completions.create(
                model="gpt-4o-mini",
                temperature=0.45,
                max_tokens=900,
                messages=[
                    {
                        "role": "system",
                        "content": "You are a meticulous career assistant that outputs strict JSON.",
                    },
                    {"role": "user", "content": prompt},
                ],
            )

            content = response.choices[0].message.content.strip()
            json_blob = JobRecommender._extract_json(content)
            parsed = json.loads(json_blob)

            cleaned: List[Dict[str, Any]] = []
            for suggestion in parsed:
                if not isinstance(suggestion, dict):
                    continue
                cleaned.append(
                    {
                        "title": suggestion.get("title") or desired_role or "Software Engineer",
                        "company": suggestion.get("company") or "Top Employer",
                        "source": suggestion.get("source") or "LinkedIn",
                        "url": suggestion.get("url"),
                        "summary": suggestion.get("summary") or "Great alignment with your stack.",
                        "key_skills": [
                            skill
                            for skill in suggestion.get("key_skills", [])
                            if isinstance(skill, str) and skill.strip()
                        ],
                    }
                )

            if cleaned:
                return cleaned
        except Exception as exc:  # pragma: no cover - API/network fallbacks
            print(f"Error generating job suggestions: {exc}")

        return JobRecommender._fallback_suggestions(desired_role, location, skills)

    @staticmethod
    def _extract_json(raw_content: str) -> str:
        if raw_content.startswith("[") and raw_content.endswith("]"):
            return raw_content

        if "```" in raw_content:
            parts = raw_content.split("```")
            for part in parts:
                part = part.strip()
                if part.startswith("[") and part.endswith("]"):
                    return part

        start = raw_content.find("[")
        end = raw_content.rfind("]")
        if start != -1 and end != -1:
            return raw_content[start : end + 1]

        raise ValueError("No JSON array found in OpenAI response")

    @staticmethod
    def _fallback_suggestions(
        desired_role: Optional[str],
        location: Optional[str],
        skills: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        role = desired_role or "Software Engineer"
        place = location or "Bangladesh"
        encoded_role = quote_plus(role)
        encoded_location = quote_plus(place)
        skills_fragment = quote_plus(",".join(skills or []) or role)
        base_skills = (skills or [])[:4]

        return [
            {
                "title": role,
                "company": "Explore LinkedIn listings",
                "source": "LinkedIn",
                "url": f"https://www.linkedin.com/jobs/search/?keywords={encoded_role}&location={encoded_location}",
                "summary": f"Find LinkedIn roles for {role} around {place}.",
                "key_skills": base_skills,
            },
            {
                "title": f"{role} (BD Jobs)",
                "company": "BD Jobs",
                "source": "BD Jobs",
                "url": f"https://jobs.bdjobs.com/jobsearch.asp?fcatId=8&q={skills_fragment}",
                "summary": "BD Jobs regularly posts local openings aligned with your stack.",
                "key_skills": base_skills,
            },
            {
                "title": f"{role} Opportunities",
                "company": "Glassdoor",
                "source": "Glassdoor",
                "url": f"https://www.glassdoor.com/Job/jobs.htm?sc.keyword={encoded_role}&locT=C&locId=115&locKeyword={encoded_location}",
                "summary": "Glassdoor adds salary insights plus interview trends.",
                "key_skills": base_skills,
            },
        ]


class ResumeContentGenerator:
    @staticmethod
    def generate_sections(profile_payload: Dict[str, Any]) -> Dict[str, Any]:
        prompt = f"""
You are a professional resume writer. Using the following profile data, craft polished resume sections.

Profile JSON:
{json.dumps(profile_payload)[:7000]}

Return ONLY valid JSON with this structure:
{{
  "summary": "short paragraph",
  "personal_details": [{{"label": "", "value": ""}}],
  "specializations": [""],
  "interests": [""],
  "interests_detailed": [""],
  "contact_items": [{{"label": "Email", "value": "value", "display": "Optional", "icon": "fa-solid fa-at"}}],
  "skills": [{{"label": "", "items": ["skill"]}}],
  "experience": [{{"period": "", "title": "", "company": "", "location": "", "highlights": ["" ]}}],
  "education": [{{"period": "", "institution": "", "degree": "", "details": ["" ]}}]
}}

Use the provided data; do not fabricate employers or dates. If data is missing, leave the arrays empty.
"""

        try:
            response = openai.chat.completions.create(
                model="gpt-4o-mini",
                temperature=0.35,
                max_tokens=900,
                messages=[
                    {
                        "role": "system",
                        "content": "You convert profile data into clean JSON resume sections.",
                    },
                    {"role": "user", "content": prompt},
                ],
            )
            raw_content = response.choices[0].message.content.strip()
            if raw_content.startswith("```"):
                if "```json" in raw_content:
                    raw_content = raw_content.split("```json", 1)[1].split("```", 1)[0].strip()
                else:
                    raw_content = raw_content.split("```", 1)[1].split("```", 1)[0].strip()
            return json.loads(raw_content)
        except Exception as exc:  # pragma: no cover - fallback path
            print(f"Error generating resume sections: {exc}")
            return ResumeContentGenerator._fallback_sections(profile_payload)

    @staticmethod
    def generate_full_document(profile_payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        prompt = f"""
You are an ATS-friendly resume builder. Using this profile JSON, create a complete HTML resume with inline CSS only.

Profile JSON:
{json.dumps(profile_payload)[:7000]}

Requirements:
- Use a clean, single-column or two-column layout in light colors (white background, blue/sky accents, dark text).
- Highlight name, headline, contact details, summary, experience, education, skills, and interests.
- Never fabricate data beyond what is inferred from the profile.
- Include subtle section dividers, rounded cards, and spacing for readability.

Return ONLY valid JSON with this structure:
{{
  "html": "<!DOCTYPE html>...full resume markup...",
  "sections": {{
    "summary": "",
    "specializations": [],
    "interests": [],
    "skills": [{{"label": "", "items": []}}],
    "experience": [{{"period": "", "title": "", "company": "", "location": "", "highlights": []}}],
    "education": [{{"period": "", "institution": "", "degree": "", "details": []}}],
    "contact_items": [{{"label": "", "value": "", "icon": ""}}],
    "personal_details": [{{"label": "", "value": ""}}]
  }}
}}
"""

        try:
            response = openai.chat.completions.create(
                model="gpt-4o-mini",
                temperature=0.3,
                max_tokens=1600,
                messages=[
                    {
                        "role": "system",
                        "content": "You turn profile JSON into complete HTML resumes with blue/white themes.",
                    },
                    {"role": "user", "content": prompt},
                ],
            )
            raw_content = response.choices[0].message.content.strip()
            if raw_content.startswith("```"):
                if "```json" in raw_content:
                    raw_content = raw_content.split("```json", 1)[1].split("```", 1)[0].strip()
                else:
                    raw_content = raw_content.split("```", 1)[1].split("```", 1)[0].strip()
            parsed = json.loads(raw_content)
            return parsed
        except Exception as exc:  # pragma: no cover - fallback path
            print(f"Error generating full CV document: {exc}")
            return None

    @staticmethod
    def _fallback_sections(profile_payload: Dict[str, Any]) -> Dict[str, Any]:
        contact_items = []
        email = profile_payload.get("email")
        if email:
            contact_items.append({"label": "Email", "value": email, "icon": "fa-solid fa-at"})
        phone = profile_payload.get("phone")
        if phone:
            contact_items.append({"label": "Phone", "value": phone, "icon": "fa-solid fa-phone"})
        location = profile_payload.get("location")
        if location:
            contact_items.append({"label": "Location", "value": location, "icon": "fa-solid fa-location-dot"})

        skills = profile_payload.get("skills") or []
        if isinstance(skills, dict):
            skills = [
                {"label": key.title(), "items": value if isinstance(value, list) else [value]}
                for key, value in skills.items()
                if value
            ]
        elif isinstance(skills, list):
            skills = [{"label": "Core Skills", "items": skills}]
        else:
            skills = []

        experience = profile_payload.get("experience") or []
        if isinstance(experience, list):
            parsed_exp = []
            for item in experience[:3]:
                if isinstance(item, str):
                    parsed_exp.append({"title": item, "highlights": [item]})
                elif isinstance(item, dict):
                    parsed_exp.append(item)
            experience = parsed_exp
        else:
            experience = []

        education = profile_payload.get("education")
        if isinstance(education, list):
            education = education[:2]
        elif education:
            education = [education]
        else:
            education = []

        return {
            "summary": profile_payload.get("summary") or profile_payload.get("about") or "",
            "personal_details": profile_payload.get("personal_details") or [],
            "specializations": profile_payload.get("specializations") or (profile_payload.get("skills") or [])[:4],
            "interests": profile_payload.get("interests") or [],
            "interests_detailed": profile_payload.get("interests_detailed") or [],
            "contact_items": contact_items,
            "skills": skills,
            "experience": experience,
            "education": education,
        }

class CareerRoadmapGenerator:
    """Create multi-phase learning plans using OpenAI with deterministic fallbacks."""

    @staticmethod
    def generate(
        target_role: str,
        timeframe_months: int,
        skills: Optional[List[str]] = None,
        available_hours: Optional[int] = None,
    ) -> Dict[str, Any]:
        skills = [skill for skill in (skills or []) if skill]
        timeframe_months = max(1, min(timeframe_months, 12))
        available_hours = available_hours or 6

        prompt = f"""
You are a seasoned tech mentor. Build a practical learning roadmap for a candidate.

Candidate details:
- Target role: {target_role}
- Timeframe: {timeframe_months} months
- Weekly study hours: {available_hours}
- Known skills: {', '.join(skills) if skills else 'General programming fundamentals'}

Return strict JSON using this shape:
{{
  "target_role": "",
  "timeframe_months": {timeframe_months},
  "weekly_time_commitment": "6-8 hours",
  "phases": [
    {{
      "name": "Phase name",
      "duration": "Weeks 1-2",
      "focus": "Short description",
      "topics": ["topic"],
      "projects": ["project idea"],
      "milestones": ["milestone"]
    }}
  ],
  "application_strategy": "When to start applying",
  "project_ideas": ["extra ideas"],
  "notes": "Motivational or resource tips"
}}

Ensure phases progress logically, include at least one hands-on project per phase, and clearly state when to begin applying for roles.
"""

        plan: Dict[str, Any]
        try:
            response = openai.chat.completions.create(
                model="gpt-4o-mini",
                temperature=0.4,
                max_tokens=1400,
                messages=[
                    {
                        "role": "system",
                        "content": "You are an encouraging tech career coach who returns concise JSON only.",
                    },
                    {"role": "user", "content": prompt},
                ],
            )
            raw_content = response.choices[0].message.content.strip()
            json_blob = CareerRoadmapGenerator._extract_json(raw_content)
            plan = json.loads(json_blob)
        except Exception as exc:  # pragma: no cover - fallback path
            print(f"Error generating roadmap via OpenAI: {exc}")
            plan = CareerRoadmapGenerator._fallback_plan(target_role, timeframe_months, skills, available_hours)

        plan.setdefault("target_role", target_role)
        plan.setdefault("timeframe_months", timeframe_months)
        plan.setdefault("weekly_time_commitment", f"{available_hours}-{available_hours + 2} hrs/week")
        plan.setdefault("phases", [])
        plan.setdefault("project_ideas", [])
        plan.setdefault("application_strategy", "Start applying once you complete the capstone project and feel confident with mock interviews.")
        plan.setdefault("notes", "Track progress weekly and schedule mock interviews.")

        plan["generated_at"] = datetime.utcnow().isoformat()
        plan["shareable_text"] = CareerRoadmapGenerator._format_text(plan)
        return plan

    @staticmethod
    def _extract_json(raw_content: str) -> str:
        if raw_content.startswith("{") and raw_content.endswith("}"):
            return raw_content

        if "```" in raw_content:
            blocks = raw_content.split("```")
            for block in blocks:
                block = block.strip()
                if block.startswith("{") and block.endswith("}"):
                    return block

        start = raw_content.find("{")
        end = raw_content.rfind("}")
        if start != -1 and end != -1:
            return raw_content[start : end + 1]

        raise ValueError("No JSON object found in OpenAI response")

    @staticmethod
    def _fallback_plan(
        target_role: str,
        timeframe_months: int,
        skills: Optional[List[str]],
        available_hours: int,
    ) -> Dict[str, Any]:
        phases: List[Dict[str, Any]] = []
        month_labels = [f"Month {idx + 1}" for idx in range(timeframe_months)]
        skill_pool = skills or ["JavaScript", "React", "APIs", "Databases"]

        for idx, label in enumerate(month_labels):
            focus = "Foundations" if idx == 0 else ("Projects & depth" if idx >= timeframe_months - 1 else "Build & iterate")
            topics = [f"Deep dive: {skill}" for skill in skill_pool[idx % len(skill_pool): (idx % len(skill_pool)) + 2]]
            projects = [f"Mini project {idx + 1}: Apply {skill_pool[idx % len(skill_pool)]} to a real dataset"]
            milestones = ["Publish progress recap", "Demo to a peer/mentor"]
            phases.append(
                {
                    "name": f"{label} - {focus}",
                    "duration": f"Weeks {idx * 4 + 1}-{(idx + 1) * 4}",
                    "focus": focus,
                    "topics": topics,
                    "projects": projects,
                    "milestones": milestones,
                }
            )

        return {
            "target_role": target_role,
            "timeframe_months": timeframe_months,
            "weekly_time_commitment": f"{available_hours}-{available_hours + 2} hrs/week",
            "phases": phases,
            "application_strategy": "Start networking in the second half and apply once you can pitch your capstone.",
            "project_ideas": [
                "Capstone: end-to-end app that mirrors the responsibilities of your target role",
                "Public portfolio with at least 2 polished case studies",
            ],
            "notes": "Use weekends for mock interviews and keep updating your CV with new wins.",
        }

    @staticmethod
    def _format_text(plan: Dict[str, Any]) -> str:
        lines = [
            f"Career Roadmap for {plan.get('target_role', 'your target role')}",
            f"Timeframe: {plan.get('timeframe_months')} months",
            f"Weekly commitment: {plan.get('weekly_time_commitment')}",
            "",
        ]
        for phase in plan.get("phases", []):
            lines.append(f"{phase.get('name', 'Phase')}: {phase.get('duration', '')}")
            lines.append(f"Focus: {phase.get('focus', '')}")
            if phase.get("topics"):
                lines.append("  Topics:")
                for topic in phase["topics"]:
                    lines.append(f"    - {topic}")
            if phase.get("projects"):
                lines.append("  Projects:")
                for project in phase["projects"]:
                    lines.append(f"    - {project}")
            if phase.get("milestones"):
                lines.append("  Milestones:")
                for milestone in phase["milestones"]:
                    lines.append(f"    - {milestone}")
            lines.append("")

        if plan.get("application_strategy"):
            lines.append(f"Application strategy: {plan['application_strategy']}")
        if plan.get("project_ideas"):
            lines.append("Additional project ideas:")
            for idea in plan["project_ideas"]:
                lines.append(f"  - {idea}")
        if plan.get("notes"):
            lines.append(f"Notes: {plan['notes']}")
        return "\n".join(lines).strip()
