import os
import uuid
from fastapi import APIRouter, UploadFile, File, Form
from services.session_store import session_db
from services.resume_service import extract_text, analyse_resume, generate_resume_questions

router = APIRouter()

SUPPORTED_ROLES = [
    "Software Engineer",
    "Data Engineer",
    "Machine Learning Engineer",
    "Full Stack Developer"
]

@router.get("/roles")
async def get_roles():
    """
    Returns the list of supported roles for the technical interview.
    """
    return {
        "success": True,
        "data": {
            "roles": SUPPORTED_ROLES
        },
        "error": None
    }

@router.post("/upload")
async def upload_resume(
    file: UploadFile = File(..., description="PDF file containing the resume"),
    role: str = Form(..., description="Role candidate is applying for")
):
    """
    Uploads a resume PDF, extracts text, analyzes skills, generates tailored questions,
    and returns a unique session key.
    """
    if role not in SUPPORTED_ROLES:
        return {
            "success": False,
            "data": None,
            "error": f"Unsupported role: '{role}'. Supported roles are: {', '.join(SUPPORTED_ROLES)}"
        }
        
    if not file.filename.endswith(".pdf"):
        return {
            "success": False,
            "data": None,
            "error": "Only PDF resumes are supported."
        }
        
    session_key = str(uuid.uuid4())
    
    # 1. Create storage directories if they do not exist
    storage_dir = "storage/resumes"
    os.makedirs(storage_dir, exist_ok=True)
    
    file_path = os.path.join(storage_dir, f"{session_key}.pdf")
    
    try:
        # 2. Write file bytes to disk
        content = await file.read()
        with open(file_path, "wb") as f:
            f.write(content)
            
        # 3. Extract text from PDF
        resume_text = extract_text(file_path)
        if not resume_text.strip():
            return {
                "success": False,
                "data": None,
                "error": "Failed to extract text from the PDF resume. The PDF may be empty or scanned images only."
            }
            
        # 4. Analyze resume via Groq
        try:
            analysis = analyse_resume(resume_text, role)
        except Exception as e:
            # Fallback if Groq API key is missing or invalid, so frontend testing is not blocked
            print(f"Groq Resume Analysis failed: {e}. Falling back to default analysis template.")
            analysis = {
                "candidate_name": "Test Candidate",
                "key_skills": ["Python", "SQL", "Git"],
                "experience_years": 1,
                "notable_projects": [],
                "education": "Unknown College",
                "resume_summary": "Default profile summary used because Groq key is not configured.",
                "strong_areas": ["Software Development"],
                "weak_areas_to_probe": ["System Architecture"]
            }
            
        # 5. Generate tailored resume questions
        try:
            resume_questions = generate_resume_questions(analysis, role)
        except Exception as e:
            print(f"Groq Questions Generation failed: {e}. Falling back to empty list.")
            resume_questions = []
            
        # 6. Store in-memory session data
        session_db[session_key] = {
            "role": role,
            "candidate_name": analysis.get("candidate_name", "Candidate"),
            "analysis": analysis,
            "resume_questions": resume_questions,
            "file_path": file_path
        }
        
        return {
            "success": True,
            "data": {
                "session_key": session_key,
                "candidate_name": analysis.get("candidate_name", "Candidate")
            },
            "error": None
        }
        
    except Exception as e:
        # Clean up file on failure if it exists
        if os.path.exists(file_path):
            try:
                os.remove(file_path)
            except:
                pass
        return {
            "success": False,
            "data": None,
            "error": f"An unexpected error occurred during resume upload: {str(e)}"
        }
