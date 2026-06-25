import json
import os
import re
from typing import Any, Dict, List, Optional

from groq import Groq

from services.resume_service import clean_json_response
from services.supabase_service import save_evaluation, save_summary


WEAK_ANSWERS = {"", "idk", "i don't know", "i dont know", "skip", "pass", "not sure", "no idea"}
SKILLS = [
    "Technical Knowledge",
    "Problem Solving",
    "Communication",
    "Confidence",
    "System Design",
    "Architecture",
    "React",
    "TensorFlow",
    "Machine Learning",
    "Databases",
]

INTERVIEW_TYPE_WEIGHTS = {
    "Technical Interview": {"technical": 0.5, "problem_solving": 0.3, "communication": 0.2},
    "HR Interview": {"communication": 0.55, "problem_solving": 0.2, "technical": 0.25},
    "Behavioral Interview": {"communication": 0.45, "problem_solving": 0.4, "technical": 0.15},
    "System Design Interview": {"technical": 0.35, "problem_solving": 0.35, "communication": 0.3},
    "Mock Interview": {"technical": 0.4, "problem_solving": 0.3, "communication": 0.3},
    "Answer Review Mode": {"communication": 0.4, "technical": 0.3, "problem_solving": 0.3},
}


def _clamp(value: float, low: int, high: int) -> int:
    return max(low, min(high, int(round(value))))


def is_weak_answer(answer: str) -> bool:
    normalized = re.sub(r"\s+", " ", (answer or "").strip().lower())
    return normalized in WEAK_ANSWERS or len(normalized) < 8


def next_difficulty(current: int, score: int, consecutive_weak: int = 0) -> int:
    if consecutive_weak >= 2:
        return max(1, current - 2)
    if score <= 3:
        return max(1, current - 1)
    if score <= 6:
        return current
    if score <= 8:
        return min(10, current + 1)
    return min(10, current + 2)


def _transcript_pairs(transcript: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    pairs = []
    pending_question = None
    for item in transcript or []:
        role = str(item.get("role", "")).lower()
        content = item.get("content") or item.get("message") or ""
        if role in {"assistant", "interviewer", "bot"}:
            pending_question = content
        elif role in {"user", "candidate", "customer"}:
            pairs.append({"question": pending_question or "", "answer": content})
            pending_question = None
    return pairs


def extract_answer_from_transcript(transcript: List[Dict[str, Any]], question: str, index: int = 0) -> str:
    normalized_question = re.sub(r"\W+", "", question.lower())
    pairs = _transcript_pairs(transcript)
    for pair in pairs:
        if normalized_question and normalized_question[:35] in re.sub(r"\W+", "", pair["question"].lower()):
            return pair["answer"]
    if index < len(pairs):
        return pairs[index]["answer"]
    return ""


def _heuristic_evaluate(question: str, answer: str, interview_type: str) -> Dict[str, Any]:
    if is_weak_answer(answer):
        score = 1
    else:
        words = len(answer.split())
        score = 4
        if words >= 20:
            score += 2
        if words >= 45:
            score += 2
        if any(term in answer.lower() for term in ["tradeoff", "scale", "complexity", "because", "example"]):
            score += 1
    score = _clamp(score, 0, 10)
    return {
        "correct_answer": "A strong answer should be accurate, specific, structured, and include tradeoffs or examples.",
        "score": score,
        "feedback": "Answer was evaluated with deterministic fallback scoring because Groq evaluation was unavailable.",
    }


def _groq_evaluate(question: str, answer: str, interview_type: str) -> Dict[str, Any]:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        return _heuristic_evaluate(question, answer, interview_type)

    client = Groq(api_key=api_key)
    prompt = f"""Evaluate this {interview_type} answer.

Question: {question}
Candidate answer: {answer}

Return ONLY strict JSON:
{{
  "correct_answer": "concise ideal answer",
  "score": 0,
  "feedback": "specific actionable feedback"
}}

The score must be an integer from 0 to 10."""
    try:
        response = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[
                {"role": "system", "content": "You are a strict interview evaluator. Output valid JSON only."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.1,
        )
        parsed = json.loads(clean_json_response(response.choices[0].message.content))
        parsed["score"] = _clamp(parsed.get("score", 0), 0, 10)
        return parsed
    except Exception as e:
        print(f"Groq evaluation failed, using fallback scoring: {e}")
        return _heuristic_evaluate(question, answer, interview_type)


def update_skill_profile(profile: Dict[str, int], question: Dict[str, Any], score: int, answer: str) -> Dict[str, int]:
    concepts = " ".join(question.get("concepts", [])).lower()
    targets = {"Technical Knowledge", "Problem Solving", "Communication", "Confidence"}
    if "system" in concepts or "design" in concepts:
        targets.update({"System Design", "Architecture"})
    if "react" in concepts or "react" in answer.lower():
        targets.add("React")
    if "tensorflow" in concepts or "tensorflow" in answer.lower():
        targets.add("TensorFlow")
    if "machine learning" in concepts or "model" in answer.lower():
        targets.add("Machine Learning")
    if "database" in concepts or "sql" in answer.lower():
        targets.add("Databases")

    delta = -1 if score <= 3 else 1 if score <= 6 else 2 if score <= 8 else 3
    for skill in targets:
        profile[skill] = _clamp(profile.get(skill, 5) + delta, 0, 10)
    return profile


def generate_summary(results: List[Dict[str, Any]], interview_type: str, skill_profile: Dict[str, int]) -> Dict[str, Any]:
    scores = [item["score"] for item in results]
    avg = sum(scores) / len(scores) if scores else 0
    technical = _clamp(avg, 0, 10)
    problem_solving = _clamp(avg + (0.5 if avg >= 7 else -0.5), 0, 10)
    communication = _clamp(sum(skill_profile.get(skill, 5) for skill in ["Communication", "Confidence"]) / 2, 0, 10)
    weights = INTERVIEW_TYPE_WEIGHTS.get(interview_type, INTERVIEW_TYPE_WEIGHTS["Technical Interview"])
    overall = (
        technical * weights["technical"]
        + problem_solving * weights["problem_solving"]
        + communication * weights["communication"]
    ) * 10
    weaknesses = [
        item["question"]
        for item in results
        if item["score"] <= 5
    ][:5]
    return {
        "overall_score": _clamp(overall, 0, 100),
        "communication": communication,
        "technical": technical,
        "problem_solving": problem_solving,
        "weaknesses": weaknesses,
        "skill_profile": skill_profile,
    }


def evaluate_interview(
    user_id: str,
    interview_id: str,
    questions: List[Dict[str, Any]],
    transcript: List[Dict[str, Any]],
    interview_type: str = "Technical Interview",
) -> Dict[str, Any]:
    results = []
    skill_profile = {skill: 5 for skill in SKILLS}
    difficulty = 3
    consecutive_weak = 0

    for index, question in enumerate(questions or []):
        question_text = question.get("question") or question.get("problem") or ""
        answer = extract_answer_from_transcript(transcript, question_text, index)
        evaluation = _groq_evaluate(question_text, answer, interview_type)
        score = _clamp(evaluation.get("score", 0), 0, 10)
        consecutive_weak = consecutive_weak + 1 if score <= 3 or is_weak_answer(answer) else 0
        difficulty = next_difficulty(difficulty, score, consecutive_weak)
        skill_profile = update_skill_profile(skill_profile, question, score, answer)
        row = {
            "user_id": user_id,
            "interview_id": interview_id,
            "question": question_text,
            "user_answer": answer,
            "correct_answer": evaluation.get("correct_answer", ""),
            "score": score,
            "feedback": evaluation.get("feedback", ""),
        }
        save_evaluation(row)
        results.append(row)

    summary = generate_summary(results, interview_type, skill_profile)
    save_summary({
        "user_id": user_id,
        "interview_id": interview_id,
        **summary,
    })
    return {"questions": results, "summary": summary, "final_difficulty": difficulty}


def is_coding_submission(transcript: List[Dict[str, Any]]) -> bool:
    text = "\n".join(str(item.get("content") or item.get("message") or "") for item in transcript or [])
    return "```" in text or bool(re.search(r"\b(def|class|function|public static|const|let)\b", text))


def ai_code_review(code: str, language: str = "python") -> Dict[str, Any]:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        return {
            "correctness": "Not reviewed; GROQ_API_KEY is not configured.",
            "logical_approach": "",
            "code_quality": "",
            "readability": "",
            "time_complexity": "",
            "space_complexity": "",
            "edge_cases": "",
            "bugs": "",
            "improvements": "",
        }
    client = Groq(api_key=api_key)
    prompt = f"""Review this {language} coding submission. Return strict JSON with keys:
correctness, logical_approach, code_quality, readability, time_complexity,
space_complexity, edge_cases, bugs, improvements.

Code:
{code}"""
    response = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[
            {"role": "system", "content": "You are a senior code reviewer. Output valid JSON only."},
            {"role": "user", "content": prompt},
        ],
        temperature=0.1,
    )
    return json.loads(clean_json_response(response.choices[0].message.content))
