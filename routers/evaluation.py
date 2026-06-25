from fastapi import APIRouter, HTTPException

from services.supabase_service import get_evaluations, get_interview_detail, get_summary


router = APIRouter()


@router.get("/{user_id}")
async def get_all_evaluations(user_id: str):
    try:
        results = get_evaluations(user_id)
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Evaluation lookup failed: {str(e)}")

    if not results:
        raise HTTPException(status_code=404, detail=f"No evaluations found for user_id: {user_id}")
    return {
        "success": True,
        "data": results,
        "error": None,
    }


@router.get("/{user_id}/{interview_id}")
async def get_single_evaluation(user_id: str, interview_id: str):
    try:
        summary = get_summary(user_id, interview_id)
        details = get_interview_detail(user_id, interview_id)
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Evaluation lookup failed: {str(e)}")

    if not summary and not details:
        raise HTTPException(
            status_code=404,
            detail=f"No evaluation found for user_id: {user_id}, interview_id: {interview_id}",
        )
    return {
        "success": True,
        "data": {
            "summary": summary,
            "questions": details,
        },
        "error": None,
    }
