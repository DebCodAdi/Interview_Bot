import os
import json
import uuid
from datetime import datetime
from fastapi import APIRouter, Query, HTTPException
from schemas.interview import StartRequest
from services.session_store import session_db, interview_sessions
from services.question_loader import load_coding_questions, load_preset_questions
from services.prompt_builder import build as build_prompt
from services.resume_service import (
    _fallback_resume_questions,
    analyse_resume,
    calculate_readiness,
    generate_coding_question,
    generate_resume_questions,
)
from services.supabase_service import get_resume
from services.evaluator import evaluate_interview

router = APIRouter()


def _questions_from_transcript(transcript):
    return [
        {"question": item.get("content") or item.get("message") or "", "concepts": []}
        for item in transcript or []
        if str(item.get("role", "")).lower() in {"assistant", "interviewer", "bot"}
    ]


def _resolve_interview_context(user_id, interview_id, call_id=None, metadata=None):
    metadata = metadata or {}
    resolved_interview_id = interview_id or metadata.get("interview_id")
    resolved_user_id = user_id or metadata.get("user_id")

    if not resolved_interview_id and call_id and str(call_id).startswith("web-"):
        possible_id = str(call_id)[4:]
        if possible_id in interview_sessions:
            resolved_interview_id = possible_id

    session = interview_sessions.get(resolved_interview_id, {}) if resolved_interview_id else {}
    if not resolved_user_id:
        resolved_user_id = session.get("user_id")

    return resolved_user_id, resolved_interview_id, session


def _evaluate_completed_interview(
    user_id,
    interview_id,
    transcript,
    role="Unknown",
    field="",
    duration=0,
    interview_type="Technical Interview",
    call_id=None,
    metadata=None,
):
    resolved_user_id, resolved_interview_id, session = _resolve_interview_context(
        user_id=user_id,
        interview_id=interview_id,
        call_id=call_id,
        metadata=metadata,
    )
    if not resolved_user_id or not resolved_interview_id:
        return None

    questions = session.get("questions") or _questions_from_transcript(transcript)
    if not questions:
        raise HTTPException(status_code=400, detail="No interview questions available for evaluation.")

    result = evaluate_interview(
        user_id=resolved_user_id,
        interview_id=resolved_interview_id,
        questions=questions,
        transcript=transcript,
        interview_type=session.get("interview_type", interview_type),
        role=session.get("role", role),
        field=field or session.get("interview_type", interview_type),
        duration=duration,
    )

    interview_sessions.pop(resolved_interview_id, None)
    session_key = session.get("session_key")
    if session_key:
        session_db.pop(session_key, None)

    return resolved_interview_id, result


@router.post("/start")
async def start_interview(payload: StartRequest):
    """
    Builds the dynamic system prompt and initiates the VAPI call.
    Returns VAPI call ID, status, and the generated system prompt.
    """
    session_key = payload.resume_session_key
    role = payload.role
    duration_mins = payload.duration_mins

    if payload.user_id:
        try:
            resume_text = get_resume(payload.user_id)
        except Exception as e:
            raise HTTPException(status_code=503, detail=f"Supabase resume lookup failed: {str(e)}")

        if not resume_text:
            raise HTTPException(status_code=404, detail=f"Resume not found for user_id: {payload.user_id}")

        preset_questions = load_preset_questions(role, payload.asked_preset_questions)
        if not preset_questions:
            raise HTTPException(status_code=404, detail=f"No preset questions found for role: {role}")

        try:
            analysis = analyse_resume(resume_text, role)
        except Exception as e:
            print(f"Groq Resume Analysis failed for Supabase flow: {e}. Falling back to default analysis template.")
            analysis = {
                "candidate_name": "Candidate",
                "key_skills": [],
                "experience_years": 0,
                "notable_projects": [],
                "education": "Unknown",
                "resume_summary": "Resume was loaded from Supabase, but automated analysis is unavailable.",
                "strong_areas": [],
                "weak_areas_to_probe": [],
            }

        preset_concepts = []
        for question in preset_questions:
            preset_concepts.extend(question.get("concepts", []) or [])

        try:
            resume_questions = generate_resume_questions(
                analysis,
                role,
                asked_resume_questions=payload.asked_resume_questions,
                preset_concepts=preset_concepts,
            )
        except Exception as e:
            print(f"Groq Resume Question Generation failed for Supabase flow: {e}. Falling back to deterministic questions.")
            asked_text = {text.lower().strip() for text in payload.asked_resume_questions}
            resume_questions = [
                q for q in _fallback_resume_questions(analysis, role)
                if q.get("question", "").lower().strip() not in asked_text
            ][:5]
            if not resume_questions:
                resume_questions = _fallback_resume_questions(analysis, role)[:5]

        readiness = calculate_readiness(analysis, role)
        analysis["engineering_readiness"] = readiness
        interview_id = str(uuid.uuid4())
        coding_question = None
        try:
            presets = load_coding_questions(role)
            coding_question = presets[0] if presets else generate_coding_question(analysis, role)
        except Exception as e:
            print(f"Coding question unavailable for Supabase flow: {e}")

        system_prompt = build_prompt(
            role=role,
            duration_mins=duration_mins,
            resume_questions=resume_questions,
            preset_questions=preset_questions,
            resume_analysis=analysis,
            coding_question=coding_question,
        )

        interview_sessions[interview_id] = {
            "user_id": payload.user_id,
            "role": role,
            "interview_type": payload.interview_type,
            "questions": preset_questions + resume_questions,
            "analysis": analysis,
        }

        return {
            "success": True,
            "data": {
                "interview_id": interview_id,
                "call_id": f"web-{interview_id}",
                "status": "prepared",
                "system_prompt": system_prompt,
                "max_duration_seconds": duration_mins * 60,
                "preset_questions": preset_questions,
                "resume_questions": resume_questions,
            },
            "error": None,
        }
    
    # 1. Load session data
    if not session_key:
        return {
            "success": False,
            "data": None,
            "error": "Either resume_session_key or user_id is required."
        }

    if session_key not in session_db:
        return {
            "success": False,
            "data": None,
            "error": "Invalid resume session key. Please upload a resume first."
        }
        
    session_data = session_db[session_key]
    
    try:
        # 2. Load preset questions for the role
        preset_questions = load_preset_questions(role, payload.asked_preset_questions)
        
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
        interview_id = str(uuid.uuid4())
        call_id = f"web-{session_key}"
        session_data["call_id"] = call_id
        session_data["interview_id"] = interview_id
        interview_sessions[interview_id] = {
            "user_id": payload.user_id,
            "role": role,
            "interview_type": payload.interview_type,
            "questions": preset_questions + session_data.get("resume_questions", []),
            "session_key": session_key,
        }
        
        return {
            "success": True,
            "data": {
                "interview_id": interview_id,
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
    if payload.get("user_id") and payload.get("interview_id"):
        user_id = payload["user_id"]
        interview_id = payload["interview_id"]
        transcript = payload.get("transcript", [])

        try:
            evaluated = _evaluate_completed_interview(
                user_id=user_id,
                interview_id=interview_id,
                transcript=transcript,
                role=payload.get("role", "Unknown"),
                field=payload.get("field", payload.get("interview_type", "")),
                duration=payload.get("duration", 0),
                interview_type=payload.get("interview_type", "Technical Interview"),
            )
        except Exception as e:
            raise HTTPException(status_code=503, detail=f"Evaluation failed: {str(e)}")

        if not evaluated:
            raise HTTPException(status_code=400, detail="Interview context not found for evaluation.")
        evaluated_interview_id, result = evaluated

        return {
            "success": True,
            "data": {
                "status": "evaluation complete",
                "interview_id": evaluated_interview_id,
                "summary": result["summary"],
                "report": result["report"],
            },
            "error": None,
        }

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
            user_id = metadata.get("user_id")
            interview_id = metadata.get("interview_id")
            field = metadata.get("field", metadata.get("interview_type", ""))
            interview_type = metadata.get("interview_type", "Technical Interview")
            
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
        user_id = payload.get("user_id")
        interview_id = payload.get("interview_id")
        field = payload.get("field", payload.get("interview_type", ""))
        interview_type = payload.get("interview_type", "Technical Interview")
        metadata = payload.get("metadata", {})
        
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

        evaluated = None
        try:
            evaluated = _evaluate_completed_interview(
                user_id=user_id,
                interview_id=interview_id,
                transcript=transcript,
                role=role,
                field=field,
                duration=duration,
                interview_type=interview_type,
                call_id=call_id,
                metadata=metadata,
            )
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=503, detail=f"Evaluation failed: {str(e)}")

        if evaluated:
            evaluated_interview_id, result = evaluated
            return {
                "success": True,
                "data": {
                    "saved": True,
                    "call_id": call_id,
                    "status": "evaluation complete",
                    "interview_id": evaluated_interview_id,
                    "summary": result["summary"],
                    "report": result["report"],
                },
                "error": None
            }
            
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
