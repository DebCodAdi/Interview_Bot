import os
import json
from typing import List, Dict, Any

try:
    from services.supabase_service import get_preset_questions
except Exception:
    get_preset_questions = None

ROLE_MAP = {
    "Software Engineer": "software_engineer",
    "Data Engineer": "data_engineer",
    "Machine Learning Engineer": "ml_engineer",
    "Full Stack Developer": "fullstack_developer"
}

def get_role_key(role: str) -> str:
    # If already mapped or matches map values, return it
    if role in ROLE_MAP.values():
        return role
    # Case-insensitive mapping lookup
    for name, key in ROLE_MAP.items():
        if name.lower() == role.lower():
            return key
    # Fallback normalization
    return role.lower().replace(" ", "_")

def get_questions_file_path() -> str:
    # Resolve the path relative to the current file
    current_dir = os.path.dirname(os.path.abspath(__file__))
    
    candidate_paths = [
        # Path 1: Default relative path (up two levels to root, then data-engineering/questions.json)
        os.path.abspath(os.path.join(current_dir, "..", "..", "data-engineering", "questions.json")),
        # Path 2: If data-engineering was copied/moved inside ai-engine
        os.path.abspath(os.path.join(current_dir, "..", "data-engineering", "questions.json")),
        # Path 3: If data-engineering is in the current working directory
        os.path.abspath(os.path.join(os.getcwd(), "data-engineering", "questions.json")),
        # Path 4: If questions.json is in the current working directory
        os.path.abspath(os.path.join(os.getcwd(), "questions.json")),
        # Path 5: Hardcoded Linux VM paths
        "/home/aditya/VMWork/data-engineering/questions.json",
        "/home/aditya/Documents/VMWork/data-engineering/questions.json",
        "/home/aditya/Documents/data-engineering/questions.json"
    ]
    
    for path in candidate_paths:
        if os.path.exists(path):
            return path
            
    # Default fallback
    return candidate_paths[0]

def load_questions(role: str) -> List[Dict[str, Any]]:
    role_key = get_role_key(role)
    file_path = get_questions_file_path()
    
    if not os.path.exists(file_path):
        return []
        
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        topics = data.get("topics", {})
        questions = topics.get(role_key, [])
        # Sort questions by difficulty ascending
        questions.sort(key=lambda x: x.get("difficulty", 5))
        return questions
    except Exception as e:
        # Avoid crashing, return empty list
        print(f"Error loading questions: {e}")
        return []

def _sort_questions(questions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return sorted(questions, key=lambda x: x.get("difficulty", 5))

def load_preset_questions(role: str, asked_preset_ids: List[str] = None) -> List[Dict[str, Any]]:
    """
    Loads preset questions from Supabase when configured, with local questions.json
    as a compatibility fallback. Already-asked preset IDs are filtered out; if the
    full set is exhausted, the cycle resets and all questions are returned.
    """
    asked_preset_ids = asked_preset_ids or []
    all_questions: List[Dict[str, Any]] = []

    if get_preset_questions:
        try:
            all_questions = get_preset_questions(role)
        except Exception as e:
            print(f"Supabase preset question load failed, falling back to questions.json: {e}")

    if not all_questions:
        all_questions = load_questions(role)

    if not all_questions:
        return []

    all_questions = _sort_questions(all_questions)
    if not asked_preset_ids:
        return all_questions

    asked = set(asked_preset_ids)
    unused = [q for q in all_questions if q.get("id") not in asked]
    return unused if unused else all_questions

def load_coding_questions(role: str) -> List[Dict[str, Any]]:
    role_key = get_role_key(role)
    file_path = get_questions_file_path()
    
    if not os.path.exists(file_path):
        return []
        
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        coding = data.get("coding", {})
        questions = coding.get(role_key, [])
        return questions
    except Exception as e:
        print(f"Error loading coding questions: {e}")
        return []
