from pydantic import BaseModel, Field
from typing import List, Optional, Any

class StartRequest(BaseModel):
    role: str = Field(..., description="Role candidate is applying for (e.g., Software Engineer)")
    duration_mins: int = Field(5, description="Interview duration in minutes")
    resume_session_key: Optional[str] = Field(None, description="The unique session key returned after resume upload")
    user_id: Optional[str] = Field(None, description="User ID for Supabase-backed interview flow")
    asked_preset_questions: List[str] = Field(default_factory=list, description="Preset question IDs already asked")
    asked_resume_questions: List[str] = Field(default_factory=list, description="Resume question texts already asked")
    interview_type: str = Field("Technical Interview", description="Interview type/scoring mode")

class CodingQuestionRequest(BaseModel):
    role: str = Field(..., description="Role name")
    resume_session_key: str = Field(..., description="Session key associated with the resume upload")

class TranscriptSave(BaseModel):
    call_id: Optional[str] = Field(None, description="Unique call ID returned from VAPI")
    user_id: Optional[str] = Field(None, description="User ID for Supabase-backed evaluation")
    interview_id: Optional[str] = Field(None, description="Interview UUID returned by /interview/start")
    transcript: List[Any] = Field(..., description="List of transcript message objects containing role and content")
    duration: int = Field(0, description="Call duration in seconds")
    timestamp: Optional[str] = Field(None, description="Time the call was recorded")
    role: str = Field("Unknown", description="Interview role")
