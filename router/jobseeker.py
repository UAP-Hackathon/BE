
import database
from fastapi import Depends, HTTPException, APIRouter, UploadFile, File, Form
from fastapi.responses import Response
from sqlalchemy.orm import Session
from fastapi import APIRouter, Depends, HTTPException, status
from database import get_db
from pydantic import BaseModel, EmailStr, Field
from dependencies import get_user_from_session
from models import User, Session as SessionModel, Job
from fastapi.responses import JSONResponse
from datetime import datetime
from uuid import uuid4
from typing import List, Dict, Any, Optional
from middleware import permission_required
from cv_processor import CVProcessor
from openai_utils import SkillAssessment, CVGenerator, JobRecommender, CareerRoadmapGenerator
from collections import Counter
import re
import json
from fastapi import Query
import random

ROADMAP_HISTORY_LIMIT = 5



router = APIRouter(
    prefix="/api/jobseeker",
    tags=["jobseeker"],
    responses={404: {"description": "Route not found"}},
)


class JobMatchResponse(BaseModel):
    job_id: int
    title: str
    company_name: str
    location: str
    salary: str
    match_score: float
    match_percentage: float
    match_summary: str
    matched_skills: List[str]
    missing_skills: List[str]
    description: Optional[str] = None


class JobSuggestion(BaseModel):
    title: str
    company: str
    source: str
    url: Optional[str]
    summary: str
    key_skills: List[str] = Field(default_factory=list)


class JobMatchSummary(BaseModel):
    total_matches: int
    average_match_percentage: float
    user_skills: List[str]
    top_missing_skills: List[str]


class JobMatchPayload(BaseModel):
    summary: JobMatchSummary
    matches: List[JobMatchResponse]
    suggestions: List[JobSuggestion]


class JobMatchFilter(BaseModel):
    min_match_score: Optional[float] = Field(0.0, ge=0.0, le=1.0, description="Minimum match score (0.0 to 1.0)")
    location: Optional[str] = None
    include_description: Optional[bool] = False

class CurrentUserID(BaseModel):
    user_id: int

class CVGenerateRequest(BaseModel):
    full_name: str
    email: EmailStr
    phone: str
    location: str
    summary: str
    job_title: str
    skills: str
    experience: str
    education: str
    languages: Optional[str] = ""
    certifications: Optional[str] = ""
    style: Optional[str] = "modern"
    color: Optional[str] = "purple"

class TextCorrectionRequest(BaseModel):
    field_name: str
    text: str


class RoadmapRequest(BaseModel):
    target_role: str = Field(..., min_length=2, max_length=80)
    timeframe_months: int = Field(..., ge=1, le=12)
    available_hours_per_week: Optional[int] = Field(None, ge=1, le=80)
    skills: Optional[List[str]] = None


class RoadmapResponse(BaseModel):
    roadmap_id: str
    target_role: str
    timeframe_months: int
    weekly_time_commitment: str
    phases: List[Dict[str, Any]] = Field(default_factory=list)
    application_strategy: str
    project_ideas: List[str] = Field(default_factory=list)
    notes: Optional[str]
    shareable_text: str
    generated_at: str
    skills_used: Optional[List[str]] = None
    generated_for: Optional[Dict[str, Any]] = None
    saved_at: Optional[str] = None


def _normalize_skills(skills: Optional[List[str]]) -> List[str]:
    if not skills:
        return []
    normalized: List[str] = []
    seen = set()
    for skill in skills:
        if not skill:
            continue
        clean = skill.strip()
        if not clean:
            continue
        fingerprint = clean.lower()
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        normalized.append(clean)
    return normalized


def _normalize_user_roadmaps(user: User, db: Session) -> List[Dict[str, Any]]:
    stored = user.career_roadmap
    changed = False
    if not stored:
        return []

    if isinstance(stored, list):
        entries = stored
    elif isinstance(stored, dict):
        entries = [stored]
        changed = True
    else:
        entries = []
        changed = True

    for entry in entries:
        if isinstance(entry, dict) and not entry.get("roadmap_id"):
            entry["roadmap_id"] = str(uuid4())
            changed = True

    if changed:
        user.career_roadmap = entries
        db.add(user)
        db.commit()
        db.refresh(user)

    return entries



@router.get("/matchJob/{user_id}", response_model=JobMatchPayload)
async def match_job(
    user_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(permission_required("MATCH_JOB")),
):  
    """Match jobs with user's skills extracted from their CV"""
    # Get the current user from the database
    user = db.query(User).filter(User.id ==     user_id).first()
        
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Check if user has uploaded a CV
    if not user.cv:
        raise HTTPException(status_code=400, detail="You need to upload your CV first to match jobs")
    
    # Process the CV to extract skills
    processor = CVProcessor()
    cv_text = processor.extract_text_from_pdf(user.cv)
    
    if not cv_text:
        raise HTTPException(status_code=400, detail="Could not extract text from your CV")
    
    # Extract key information including skills
    key_info = processor.extract_key_info(cv_text) or {}

    def _flatten_skills(skills_payload):
        flattened = []
        if isinstance(skills_payload, dict):
            for value in skills_payload.values():
                if isinstance(value, list):
                    flattened.extend([skill for skill in value if skill])
                elif isinstance(value, str):
                    flattened.append(value)
        elif isinstance(skills_payload, list):
            flattened.extend([skill for skill in skills_payload if skill])
        elif isinstance(skills_payload, str):
            flattened.append(skills_payload)
        return flattened

    def _prettify_skills(skills_list):
        pretty = []
        for skill in skills_list:
            skill = (skill or "").strip()
            if not skill:
                continue
            pretty.append(skill.replace("_", " ").title())
        return pretty

    user_skills = _flatten_skills(key_info.get('skills'))
    if not user_skills and key_info.get('skills_flat'):
        user_skills = _flatten_skills(key_info.get('skills_flat'))
    if not user_skills and key_info.get('basic_info', {}).get('headline'):
        user_skills = _flatten_skills(key_info.get('headline'))
    
    # If no skills found, try to extract skills from the full text
    if not user_skills:
        # Simple skill extraction from full text as fallback
        common_tech_skills = [
            "python", "java", "javascript", "html", "css", "react", "angular", "vue", 
            "node", "express", "django", "flask", "spring", "hibernate", "sql", "nosql", 
            "mongodb", "postgresql", "mysql", "oracle", "aws", "azure", "gcp", "docker", 
            "kubernetes", "jenkins", "git", "ci/cd", "agile", "scrum", "rest", "graphql",
            "machine learning", "ai", "data science", "tensorflow", "pytorch", "nlp",
            "mobile", "android", "ios", "swift", "kotlin", "flutter", "react native"
        ]
        
        # Extract skills by looking for common tech keywords
        for skill in common_tech_skills:
            # Use word boundaries to find whole words
            pattern = r'\b' + re.escape(skill) + r'\b'
            if re.search(pattern, cv_text.lower()):
                user_skills.append(skill)
    
    # Normalize user skills (lowercase)
    user_skills = [skill.lower().strip() for skill in user_skills if isinstance(skill, str)]
    user_skills = list(dict.fromkeys(user_skills))  # Preserve order, remove duplicates
    
    # Get all jobs
    jobs = db.query(Job).all()
    
    # Calculate match scores
    job_matches = []
    missing_counter: Counter = Counter()

    filter_params = JobMatchFilter()
    
    for job in jobs:
        # Get job skills and normalize
        job_skills = [skill.lower().strip() for skill in (job.skills or []) if isinstance(skill, str)]
        
        # Find matching skills
        matched_skills_raw = [skill for skill in user_skills if skill in job_skills]
        missing_skills_raw = [skill for skill in job_skills if skill not in user_skills]
        missing_counter.update(missing_skills_raw)
        
        # Calculate match score (percentage of job skills matched)
        match_score = len(matched_skills_raw) / len(job_skills) if job_skills else 0
        
        # Apply filters
        if filter_params:
            # Filter by minimum match score
            if match_score < filter_params.min_match_score:
                continue
                
            # Filter by location if specified
            if filter_params.location and filter_params.location.lower() not in job.location.lower():
                continue
        
        # Create job match object
        match_percentage = round(match_score * 100, 1)
        match_summary = f"Matched {len(matched_skills_raw)} of {len(job_skills) or 1} required skills"

        job_match = {
            "job_id": job.id,
            "title": job.title,
            "company_name": job.company_name,
            "location": job.location,
            "salary": job.salary,
            "match_score": match_score,
            "match_percentage": match_percentage,
            "match_summary": match_summary,
            "matched_skills": _prettify_skills(matched_skills_raw),
            "missing_skills": _prettify_skills(missing_skills_raw),
        }
        
        # Include description if requested
        if filter_params and filter_params.include_description:
            job_match["description"] = job.description
        
        job_matches.append(job_match)
    
    # Sort by match score (highest first)
    job_matches.sort(key=lambda x: x["match_score"], reverse=True)

    total_matches = len(job_matches)
    average_match = round(
        sum(job["match_percentage"] for job in job_matches) / total_matches, 1
    ) if total_matches else 0.0
    top_missing_skills_raw = [skill for skill, _ in missing_counter.most_common(8)]
    top_missing_skills = _prettify_skills(top_missing_skills_raw)

    suggestions = JobRecommender.suggest_jobs(
        skills=user_skills,
        desired_role=user.job_title or None,
        location=key_info.get('location') or key_info.get('basic_info', {}).get('location') or user.company_name,
        missing_skills=top_missing_skills_raw,
    )

    summary = {
        "total_matches": total_matches,
        "average_match_percentage": average_match,
        "user_skills": _prettify_skills(user_skills),
        "top_missing_skills": top_missing_skills,
    }

    return {
        "summary": summary,
        "matches": job_matches,
        "suggestions": suggestions,
    }


@router.get("/jobs", response_model=List[Dict[str, Any]])
async def get_all_jobs(db: Session = Depends(get_db)):
    """Get all available jobs"""
    jobs = db.query(Job).all()
    
    result = []
    for job in jobs:
        result.append({
            "id": job.id,
            "title": job.title,
            "company_name": job.company_name,
            "location": job.location,
            "salary": job.salary,
            "skills": job.skills,
            "experience": job.experience,
            "created_at": job.created_at.isoformat() if job.created_at else None
        })
    
    return result


class JobId(BaseModel):
    job_id: int
    
@router.post("/jobs", response_model=Dict[str, Any])
async def get_job(job_id: JobId, db: Session = Depends(get_db)):
    """Get a specific job by ID"""
    job = db.query(Job).filter(Job.id == job_id.job_id).first()
    
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    
    return {
        "id": job.id,
        "title": job.title,
        "description": job.description,
        "company_name": job.company_name,
        "location": job.location,
        "salary": job.salary,
        "skills": job.skills,
        "experience": job.experience,
        "created_at": job.created_at.isoformat() if job.created_at else None
    }


class SkillAssessmentRequest(BaseModel):
    skills: Optional[List[str]] = None
    job_id: Optional[int] = None
    num_questions: Optional[int] = Field(5, ge=1, le=10)
    question_type: Optional[str] = Field("mixed", description="Type of questions: mcq, short_answer, or mixed")

class ReactUIRequest(BaseModel):
    ui_type: str = Field(..., description="Type of UI to generate (e.g., 'landing-page', 'dashboard', 'form', 'e-commerce', 'social-media', 'admin-panel')")
    features: Optional[List[str]] = Field(["responsive", "dark-mode"], description="Features to include in the UI")
    difficulty: Optional[str] = Field("medium", description="Difficulty level: easy, medium, hard")
    description: Optional[str] = Field(None, description="Additional description of what the UI should do")


class ReactExamSubmission(BaseModel):
    exam_id: str
    answers: Optional[List[Dict[str, Any]]] = None
    code: Optional[str] = None
    requirements: Optional[List[str]] = None
    metadata: Optional[Dict[str, Any]] = None


@router.get("/generate-assessment")
async def generate_assessment(
    skills: Optional[List[str]] = Query(
        None,
        description="Repeat the query param for each skill, e.g. ?skills=python&skills=aws",
    ),
    question_type: str = Query(
        "mixed",
        description="mcq, short_answer, or mixed",
        regex="^(mcq|short_answer|mixed)$",
    ),
    num_questions: Optional[int] = Query(
        None,
        ge=4,
        le=10,
        description="Number of questions to generate (4-10)",
    ),
    db: Session = Depends(get_db),
    user: User = Depends(get_user_from_session),
):
    """
    Generate an assessment by either using the provided skills or, if no skills
    are supplied, auto-detecting them from the user's uploaded CV.
    """
    question_type = (question_type or "mixed").lower()
    if question_type not in {"mcq", "short_answer", "mixed"}:
        question_type = "mixed"
    if num_questions is None:
        num_questions = random.randint(5, 10)

    skills_to_assess: List[str] = []

    if skills:
        # Support a single comma-delimited value coming from legacy clients
        normalized: List[str] = []
        for entry in skills:
            if not entry:
                continue
            normalized.extend([skill.strip() for skill in entry.split(",") if skill.strip()])
        skills_to_assess = normalized
    else:
        if not user or not user.cv:
            raise HTTPException(
                status_code=400,
                detail="You need to upload your CV or specify skills to assess",
            )

        processor = CVProcessor()
        cv_text = processor.extract_text_from_pdf(user.cv)

        if not cv_text:
            raise HTTPException(status_code=400, detail="Could not extract text from your CV")

        key_info = processor.extract_key_info(cv_text)
        user_skills = key_info.get("skills", []) or []

        if not user_skills:
            common_tech_skills = [
                "python", "java", "javascript", "html", "css", "react", "angular", "vue",
                "node", "express", "django", "flask", "spring", "hibernate", "sql", "nosql",
                "mongodb", "postgresql", "mysql", "oracle", "aws", "azure", "gcp", "docker",
                "kubernetes", "jenkins", "git", "ci/cd", "agile", "scrum", "rest", "graphql",
                "machine learning", "ai", "data science", "tensorflow", "pytorch", "nlp",
                "mobile", "android", "ios", "swift", "kotlin", "flutter", "react native",
            ]

            lower_text = cv_text.lower()
            for skill in common_tech_skills:
                pattern = r"\b" + re.escape(skill) + r"\b"
                if re.search(pattern, lower_text):
                    user_skills.append(skill)

        skills_to_assess = user_skills

    skills_to_assess = [skill.lower() for skill in skills_to_assess]
    skills_to_assess = list(dict.fromkeys(skills_to_assess))  # preserve order, remove dupes

    if not skills_to_assess:
        raise HTTPException(status_code=400, detail="No skills found to assess")

    questions = SkillAssessment.generate_questions(
        skills=skills_to_assess,
        num_questions=num_questions,
        question_type=question_type,
    )

    if not questions:
        raise HTTPException(status_code=500, detail="Failed to generate assessment questions")

    return {
        "skills_assessed": skills_to_assess,
        "questions": questions,
    }


class AnswerSubmission(BaseModel):
    question: Dict[str, Any]
    answer: str


@router.post("/evaluate-answer")
async def evaluate_answer(
    submission: AnswerSubmission,
    db: Session = Depends(get_db)
):
    """Evaluate a user's answer to an assessment question"""
    # Get the current user from the database
    if isinstance(current_user, dict):
        user = db.query(User).filter(User.id == current_user["id"]).first()
    else:
        user = current_user
        
        
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Validate the question format
    required_fields = ["question", "type"]
    if submission.question["type"] == "mcq":
        required_fields.extend(["options", "correct_answer"])
    elif submission.question["type"] == "short_answer":
        required_fields.extend(["sample_answer", "key_points"])
    
    for field in required_fields:
        if field not in submission.question:
            raise HTTPException(status_code=400, detail=f"Question is missing required field: {field}")
    
    # Evaluate the answer
    evaluation = SkillAssessment.evaluate_answer(submission.question, submission.answer)
    
    return {
        "question": submission.question["question"],
        "user_answer": submission.answer,
        "evaluation": evaluation
    }


@router.post("/generate-cv")
async def generate_cv(
    request: CVGenerateRequest,
    user: User = Depends(get_user_from_session),
):
    """Generate CV HTML content using OpenAI."""
    content = CVGenerator.generate_cv_html(request.dict())
    if not content:
        raise HTTPException(status_code=500, detail="Failed to generate CV content. Please try again.")
    return {"content": content}


@router.post("/correct-text")
async def correct_text(
    request: TextCorrectionRequest,
    user: User = Depends(get_user_from_session),
):
    """Return corrected CV section text."""
    corrected = CVGenerator.correct_text(request.field_name, request.text)
    if corrected is None:
        raise HTTPException(status_code=500, detail="Failed to correct text. Please try again.")
    return {"corrected_text": corrected}


@router.get("/roadmap", response_model=List[RoadmapResponse])
async def get_career_roadmap(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_user_from_session),
):
    user_id = current_user["id"] if isinstance(current_user, dict) else current_user.id
    user = db.query(User).filter(User.id == user_id).first()
    if not user or not user.career_roadmap:
        raise HTTPException(status_code=404, detail="No saved roadmap yet")
    return _normalize_user_roadmaps(user, db)


@router.post("/roadmap", response_model=RoadmapResponse)
async def generate_career_roadmap(
    request: RoadmapRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_user_from_session),
):
    user_id = current_user["id"] if isinstance(current_user, dict) else current_user.id
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    selected_skills = _normalize_skills(request.skills)

    if not selected_skills and user.cv:
        processor = CVProcessor()
        cv_text = processor.extract_text_from_pdf(user.cv)
        if cv_text:
            key_info = processor.extract_key_info(cv_text) or {}
            cv_skills = key_info.get("skills") or key_info.get("skills_flat") or []
            if isinstance(cv_skills, dict):
                aggregated = []
                for value in cv_skills.values():
                    if isinstance(value, list):
                        aggregated.extend(value)
                    elif isinstance(value, str):
                        aggregated.append(value)
                selected_skills = _normalize_skills(aggregated)
            else:
                selected_skills = _normalize_skills(cv_skills)

    roadmap = CareerRoadmapGenerator.generate(
        target_role=request.target_role,
        timeframe_months=request.timeframe_months,
        skills=selected_skills,
        available_hours=request.available_hours_per_week,
    )

    if not roadmap:
        raise HTTPException(status_code=500, detail="Unable to generate roadmap at this time")

    roadmap["roadmap_id"] = roadmap.get("roadmap_id") or str(uuid4())
    roadmap["skills_used"] = selected_skills
    roadmap["generated_for"] = {
        "id": user.id,
        "name": user.name,
        "email": user.email,
    }
    roadmap["saved_at"] = datetime.utcnow().isoformat()

    existing = _normalize_user_roadmaps(user, db)
    updated = [roadmap] + existing

    if len(updated) > ROADMAP_HISTORY_LIMIT:
        updated = updated[:ROADMAP_HISTORY_LIMIT]

    user.career_roadmap = updated
    db.add(user)
    db.commit()
    db.refresh(user)

    return roadmap


class BatchAnswerSubmission(BaseModel):
    questions_and_answers: List[AnswerSubmission]


def _evaluate_react_code(code: str, requirements: Optional[List[str]] = None) -> Dict[str, Any]:
    """Lightweight heuristic evaluation of a submitted React component."""
    normalized_code = code or ""
    code_lower = normalized_code.lower()
    if not normalized_code.strip():
        return {
            "summary": {
                "total_score": 0,
                "max_possible_score": 100,
                "percentage": 0,
                "grade": "F",
                "pass": False,
                "status": "No submission received",
            },
            "strengths": [],
            "improvements": ["Submit your code to receive feedback."],
            "requirement_coverage": [],
            "checks": [],
        }

    checks = [
        {
            "label": "Component structure",
            "pattern": r"function\s+[A-Z]\w+|const\s+[A-Z]\w+\s*=\s*\(",
            "weight": 12,
            "success": "Named React component detected.",
            "failure": "Wrap your UI in a named React component.",
        },
        {
            "label": "State management",
            "pattern": r"useState",
            "weight": 12,
            "success": "Uses React state via useState.",
            "failure": "Demonstrate state management with useState or similar hooks.",
        },
        {
            "label": "Effects / lifecycle",
            "pattern": r"useEffect",
            "weight": 8,
            "success": "Handles lifecycle logic with useEffect.",
            "failure": "Explain lifecycle concerns or include a useEffect hook.",
        },
        {
            "label": "Event handling",
            "pattern": r"on(click|change|submit|input)=",
            "weight": 10,
            "success": "Includes interactive event handlers.",
            "failure": "Add event handlers (onClick, onChange, etc.) to show interactivity.",
        },
        {
            "label": "List or conditional rendering",
            "pattern": r"\.map\(|\?\s*:|&&",
            "weight": 10,
            "success": "Uses conditional or list rendering.",
            "failure": "Demonstrate list or conditional rendering for richer UI.",
        },
        {
            "label": "Styling / classes",
            "pattern": r"className=",
            "weight": 8,
            "success": "Applies styling via className attributes.",
            "failure": "Add styling via className or CSS modules.",
        },
        {
            "label": "Accessibility",
            "pattern": r"aria-|role=",
            "weight": 5,
            "success": "Includes accessibility attributes.",
            "failure": "Add aria labels or roles to improve accessibility.",
        },
        {
            "label": "Responsive hints",
            "pattern": r"(sm:|md:|lg:)",
            "weight": 5,
            "success": "Contains responsive utility classes.",
            "failure": "Demonstrate responsiveness (responsive classes or media queries).",
        },
    ]

    check_results: List[Dict[str, Any]] = []
    strengths: List[str] = []
    improvements: List[str] = []
    total_weight = sum(check["weight"] for check in checks)
    score = 0

    for check in checks:
        pattern = re.compile(check["pattern"], re.IGNORECASE)
        passed = bool(pattern.search(normalized_code))
        check_results.append({"label": check["label"], "passed": passed, "weight": check["weight"]})
        if passed:
            score += check["weight"]
            strengths.append(check["success"])
        else:
            improvements.append(check["failure"])

    # Reward overall code length/complexity (up to 10 points)
    line_count = len([line for line in normalized_code.splitlines() if line.strip()])
    complexity_points = min(int(line_count / 15), 10)
    total_weight += 10
    score += complexity_points

    requirement_feedback: List[Dict[str, Any]] = []
    requirement_weight = 0
    if requirements:
        for requirement in requirements:
            keywords = [word for word in re.findall(r"[a-zA-Z]+", requirement.lower()) if len(word) > 4]
            covered = any(keyword in code_lower for keyword in keywords[:3])
            requirement_feedback.append(
                {
                    "requirement": requirement,
                    "covered": covered,
                    "feedback": "Addressed in the submission." if covered else "Could be highlighted more clearly.",
                }
            )
            requirement_weight += 5
            if covered:
                score += 5

    total_weight += requirement_weight
    percentage = (score / total_weight * 100) if total_weight else 0

    def _grade(value: float) -> str:
        if value >= 90:
            return "A"
        if value >= 80:
            return "B"
        if value >= 70:
            return "C"
        if value >= 60:
            return "D"
        return "F"

    summary = {
        "total_score": round(score),
        "max_possible_score": total_weight,
        "percentage": round(percentage, 2),
        "grade": _grade(percentage),
        "pass": percentage >= 70,
        "status": "Pass" if percentage >= 70 else "Needs Improvement",
    }

    return {
        "summary": summary,
        "strengths": strengths,
        "improvements": improvements,
        "requirement_coverage": requirement_feedback,
        "checks": check_results,
        "lines_of_code": line_count,
    }

@router.post("/react-ui-task")
async def get_react_ui_task(
    request: ReactUIRequest,
    db: Session = Depends(get_db)
):
    """Generate a React UI development task using AI"""

    
    # Set task difficulty
    difficulty_level = request.difficulty.lower()
    
    # Generate a dynamic UI task using OpenAI
    ui_task = SkillAssessment.generate_react_ui_task(
        ui_type=request.ui_type,
        difficulty=difficulty_level,
        features=request.features,
        description=request.description
    )
    
    # Generate a unique task ID
    task_id = f"react-ui-{datetime.now().timestamp()}"    
    return {
        "task_id": task_id,
        "ui_type": request.ui_type,
        "difficulty": difficulty_level,
        "task": ui_task,
        "submission_instructions": "Create a React application implementing this UI. Submit a GitHub repository link with your solution."
    }


@router.post("/evaluate-react-exam")
async def evaluate_react_exam(
    submission: ReactExamSubmission,
    current_user: User = Depends(get_user_from_session),
    db: Session = Depends(get_db)
):
    """Evaluate a React frontend exam submission"""
    user_id = current_user["id"] if isinstance(current_user, dict) else current_user.id
    user = db.query(User).filter(User.id == user_id).first()
    
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # If raw code is provided, run the lightweight reviewer
    if submission.code:
        evaluation = _evaluate_react_code(submission.code, submission.requirements)
        evaluation["exam_id"] = submission.exam_id
        return evaluation
    
    answers = submission.answers or []
    results = []
    total_score = 0
    max_possible_score = len(answers) * 10  # Each question is worth 10 points
    
    for answer in answers:
        if answer.get("type") == "mcq":
            is_correct = answer.get("user_answer", "") == answer.get("correct_answer", "")
            score = 10 if is_correct else 0
            
            results.append({
                "question": answer.get("question"),
                "user_answer": answer.get("user_answer"),
                "correct_answer": answer.get("correct_answer"),
                "score": score,
                "feedback": "Correct!" if is_correct else "Incorrect. The correct answer is: " + answer.get("correct_answer", "")
            })
            
            total_score += score
        else:
            user_answer = answer.get("user_answer", "").lower()
            key_points = answer.get("key_points", [])
            matched_points = [point for point in key_points if point.lower() in user_answer]
            point_score = len(matched_points) / len(key_points) if key_points else 0
            score = round(point_score * 10)
            
            results.append({
                "question": answer.get("question"),
                "user_answer": answer.get("user_answer"),
                "score": score,
                "feedback": f"You covered {len(matched_points)} out of {len(key_points)} key points.",
                "key_points_covered": matched_points,
                "key_points_missed": [point for point in key_points if point.lower() not in user_answer]
            })
            
            total_score += score
    
    percentage = (total_score / max_possible_score * 100) if max_possible_score > 0 else 0
    
    return {
        "exam_id": submission.exam_id,
        "results": results,
        "summary": {
            "total_score": total_score,
            "max_possible_score": max_possible_score,
            "percentage": round(percentage, 2),
            "pass": percentage >= 70,
            "grade": "A" if percentage >= 90 else "B" if percentage >= 80 else "C" if percentage >= 70 else "D" if percentage >= 60 else "F"
        }
    }


@router.post("/evaluate-assessment")
async def evaluate_assessment(
    submission: BatchAnswerSubmission,
    db: Session = Depends(get_db)
):
    """Evaluate all answers in a skill assessment"""
    # Get the current user from the database
    if isinstance(current_user, dict):
        user = db.query(User).filter(User.id == current_user["id"]).first()
    else:
        user = current_user
        
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    results = []
    total_score = 0
    max_possible_score = 0
    
    for qa_pair in submission.questions_and_answers:
        # Evaluate each answer
        evaluation = SkillAssessment.evaluate_answer(qa_pair.question, qa_pair.answer)
        
        result = {
            "question": qa_pair.question["question"],
            "user_answer": qa_pair.answer,
            "evaluation": evaluation
        }
        
        results.append(result)
        
        # Calculate scores for summary
        if qa_pair.question["type"] == "mcq":
            max_possible_score += 10
            if evaluation.get("is_correct", False):
                total_score += 10
        else:  # short_answer
            max_possible_score += 10
            total_score += evaluation.get("score", 0)
    
    # Calculate overall percentage
    percentage = (total_score / max_possible_score * 100) if max_possible_score > 0 else 0
    
    return {
        "results": results,
        "summary": {
            "total_score": total_score,
            "max_possible_score": max_possible_score,
            "percentage": round(percentage, 2),
            "pass": percentage >= 70  # Consider 70% as passing score
        }
    }
    
