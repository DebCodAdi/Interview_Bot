import os
import json
from datetime import datetime
from fastapi import APIRouter, Query, HTTPException
from schemas.interview import StartRequest, TranscriptSave
from services.session_store import session_db
from services.question_loader import load_questions, load_coding_questions
from services.prompt_builder import build as build_prompt
from services.vapi_service import start_call
from services.resume_service import generate_coding_question

router = APIRouter()

@router.post("/start")
async def start_interview(payload: StartRequest):
    """
    Builds the dynamic system prompt and initiates the VAPI call.
    Returns VAPI call ID, status, and the generated system prompt.
    """
    session_key = payload.resume_session_key
    role = payload.role
    duration_mins = payload.duration_mins
    
    # 1. Load session data
    if session_key not in session_db:
        return {
            "success": False,
            "data": None,
            "error": "Invalid resume session key. Please upload a resume first."
        }
        
    session_data = session_db[session_key]
    
    try:
        # 2. Load preset questions for the role
        preset_questions = load_questions(role)
        
        # 3. Pre-fetch or load coding question (needed for the system prompt Part 2 description)
        coding_question = session_data.get("coding_question")
        if not coding_question:
            # Try loading preset coding question
            presets = load_coding_questions(role)
            if presets:
                coding_question = presets[0]
            else:
                try:
                    # Fallback to dynamic Groq generation
                    coding_question = generate_coding_question(session_data["analysis"], role)
                except Exception as e:
                    print(f"Failed to dynamically generate coding question for start: {e}")
                    coding_question = None
            # Cache it in the session
            session_data["coding_question"] = coding_question
            
        # 4. Compile the system prompt
        system_prompt = build_prompt(
            role=role,
            duration_mins=duration_mins,
            resume_questions=session_data.get("resume_questions", []),
            preset_questions=preset_questions,
            resume_analysis=session_data.get("analysis", {}),
            coding_question=coding_question
        )
        
        # Print compiled prompt to terminal console for direct visibility
        print("\n==================================================")
        print("COMPILED SYSTEM PROMPT (SESSION BRIEF) FOR VAPI:")
        print("==================================================")
        print(system_prompt[:2500])
        print("... [TRUNCATED FOR CONSOLE PRINTING] ...")
        print("==================================================\n")
        
        # 5. Prepare WebRTC session metadata
        max_duration_seconds = duration_mins * 60
        call_id = f"web-{session_key}"
        session_data["call_id"] = call_id
        
        return {
            "success": True,
            "data": {
                "call_id": call_id,
                "status": "prepared",
                "system_prompt": system_prompt,
                "max_duration_seconds": max_duration_seconds
            },
            "error": None
        }
        
    except Exception as e:
        print(f"Error starting interview: {e}")
        return {
            "success": False,
            "data": None,
            "error": f"An error occurred while setting up the interview call: {str(e)}"
        }

@router.get("/coding-question")
async def get_interview_coding_question(
    role: str = Query(..., description="Interview role"),
    resume_session_key: str = Query(..., description="Unique resume session key")
):
    """
    Returns the coding question assigned to the candidate.
    Uses caching and optimizes by serving preset questions first.
    """
    if resume_session_key not in session_db:
        return {
            "success": False,
            "data": None,
            "error": "Invalid resume session key."
        }
        
    session_data = session_db[resume_session_key]
    
    # 1. Check if already cached in session
    if "coding_question" in session_data and session_data["coding_question"]:
        cq = session_data["coding_question"]
        return {
            "success": True,
            "data": {
                "problem": cq.get("problem"),
                "examples": cq.get("examples", []),
                "test_cases": cq.get("test_cases", []),
                "language_options": cq.get("language_options", ["python", "java", "cpp"])
            },
            "error": None
        }
        
    try:
        # 2. Check preset question bank first (Optimization)
        presets = load_coding_questions(role)
        if presets:
            cq = presets[0]
            print(f"Serving preset coding question for role: {role}")
        else:
            # 3. Fallback to generating dynamically via Groq
            print(f"No preset coding question found. Generating dynamically for role: {role}")
            cq = generate_coding_question(session_data.get("analysis", {}), role)
            
        # 4. Cache and return
        session_data["coding_question"] = cq
        
        return {
            "success": True,
            "data": {
                "problem": cq.get("problem"),
                "examples": cq.get("examples", []),
                "test_cases": cq.get("test_cases", []),
                "language_options": cq.get("language_options", ["python", "java", "cpp"])
            },
            "error": None
        }
        
    except Exception as e:
        return {
            "success": False,
            "data": None,
            "error": f"Failed to retrieve coding question: {str(e)}"
        }

@router.post("/transcript")
async def save_interview_transcript(payload: dict):
    """
    Saves the interview transcript. Supports both VAPI webhook formats
    (end-of-call-report) and standard direct POST payloads.
    """
    # 1. Check if this is a VAPI end-of-call webhook
    if "message" in payload and isinstance(payload["message"], dict):
        message = payload["message"]
        event_type = message.get("type")
        
        if event_type == "end-of-call-report":
            call = message.get("call", {})
            call_id = call.get("id")
            
            # Extract metadata
            metadata = call.get("metadata", {})
            role = metadata.get("role", "Unknown")
            duration = call.get("duration", 0)
            timestamp = message.get("timestamp") or datetime.utcnow().isoformat()
            
            # Normalize Vapi transcript messages to a clean structure
            raw_messages = message.get("artifact", {}).get("messages", [])
            transcript = []
            for msg in raw_messages:
                msg_role = msg.get("role")
                msg_content = msg.get("message") or msg.get("content")
                if msg_role and msg_content:
                    # Vapi uses 'bot'/'assistant' or 'user'/'customer'
                    normalized_role = "interviewer" if msg_role in ["bot", "assistant"] else "candidate"
                    transcript.append({
                        "role": normalized_role,
                        "content": msg_content
                    })
                    
            if not transcript and "transcript" in message.get("artifact", {}):
                # Fallback if messages list is empty but raw transcript string exists
                transcript = [{"role": "system", "content": message["artifact"]["transcript"]}]
        else:
            # Ignore other events like 'speech-started' or 'assistant-request'
            return {
                "success": True,
                "data": {
                    "saved": False,
                    "ignored": True,
                    "reason": f"Ignored event type: {event_type}"
                },
                "error": None
            }
    else:
        # 2. Standard direct payload (e.g., Postman unit tests)
        call_id = payload.get("call_id")
        transcript = payload.get("transcript", [])
        duration = payload.get("duration", 0)
        timestamp = payload.get("timestamp") or datetime.utcnow().isoformat()
        role = payload.get("role", "Unknown")
        
    if not call_id:
        return {
            "success": False,
            "data": None,
            "error": "call_id is required."
        }
        
    # 3. Save to disk
    storage_dir = "storage/transcripts"
    os.makedirs(storage_dir, exist_ok=True)
    
    file_path = os.path.join(storage_dir, f"{call_id}.json")
    
    save_data = {
        "call_id": call_id,
        "role": role,
        "duration": duration,
        "timestamp": timestamp,
        "transcript": transcript
    }
    
    try:
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(save_data, f, indent=2, ensure_ascii=False)
            
        return {
            "success": True,
            "data": {
                "saved": True,
                "call_id": call_id
            },
            "error": None
        }
    except Exception as e:
        return {
            "success": False,
            "data": None,
            "error": f"Failed to save transcript file: {str(e)}"
        }

@router.get("/transcript/{call_id}")
async def get_interview_transcript(call_id: str):
    """
    Fetches the saved interview transcript for the given call ID.
    """
    file_path = os.path.join("storage/transcripts", f"{call_id}.json")
    
    if not os.path.exists(file_path):
        return {
            "success": False,
            "data": None,
            "error": f"Transcript not found for call ID: {call_id}"
        }
        
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            
        return {
            "success": True,
            "data": data,
            "error": None
        }
    except Exception as e:
        return {
            "success": False,
            "data": None,
            "error": f"Failed to read transcript file: {str(e)}"
        }
