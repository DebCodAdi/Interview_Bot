import os
from typing import Any, Dict, List, Optional


_client = None


def _get_client():
    global _client
    if _client is not None:
        return _client

    url = os.getenv("SUPABASE_URL")
    key = os.getenv("SUPABASE_KEY")
    if not url or not key:
        raise RuntimeError("SUPABASE_URL and SUPABASE_KEY must be configured.")

    try:
        from supabase import create_client
    except ImportError as exc:
        raise RuntimeError("The 'supabase' package is not installed. Run: pip install -r requirements.txt") from exc

    _client = create_client(url, key)
    return _client


def _execute_select(table: str, filters: Dict[str, Any], single: bool = False):
    query = _get_client().table(table).select("*")
    for key, value in filters.items():
        query = query.eq(key, value)
    result = query.execute()
    data = result.data or []
    return data[0] if single and data else data


def get_resume(user_id: str) -> Optional[str]:
    row = _execute_select("resumes", {"user_id": user_id}, single=True)
    if not row:
        return None
    return row.get("resume_text")


def get_preset_questions(role: str) -> List[Dict[str, Any]]:
    return _execute_select("preset_questions", {"role": role}) or []


def save_evaluation(data: Dict[str, Any]):
    return _get_client().table("evaluations").insert(data).execute()


def save_summary(data: Dict[str, Any]):
    try:
        return _get_client().table("interview_summary").insert(data).execute()
    except Exception:
        optional_fields = {"skill_profile", "report"}
        if not optional_fields.intersection(data):
            raise
        compatible_data = dict(data)
        for field in optional_fields:
            compatible_data.pop(field, None)
        return _get_client().table("interview_summary").insert(compatible_data).execute()


def get_evaluations(user_id: str) -> List[Dict[str, Any]]:
    return _execute_select("interview_summary", {"user_id": user_id}) or []


def get_interview_detail(user_id: str, interview_id: str) -> List[Dict[str, Any]]:
    return _execute_select("evaluations", {"user_id": user_id, "interview_id": interview_id}) or []


def get_summary(user_id: str, interview_id: str) -> Optional[Dict[str, Any]]:
    return _execute_select("interview_summary", {"user_id": user_id, "interview_id": interview_id}, single=True)
