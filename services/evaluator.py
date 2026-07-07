import json
import os
import re
from typing import Any, Dict, List, Optional

from groq import Groq

from services.resume_service import clean_json_response
from services.supabase_service import save_evaluation, save_summary


REPORT_RECOMMENDATIONS = {"Strong Hire", "Hire", "Borderline", "No Hire"}
REPORT_SKILL_LEVELS = {"Strong", "Intermediate", "Beginner"}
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


EVALUATION_REPORT_SYSTEM_PROMPT = """You are a Senior Technical Interviewer with over 15 years of experience hiring candidates for software engineering and technology roles.

Your task is to evaluate an interview ONLY from the conversation provided.

Evaluate fairly and objectively.

Never assume information that the candidate did not mention.

If the candidate does not answer a question or gives an incomplete response, reduce the score appropriately.

Do NOT inflate scores.

Do NOT reward confidence without technical correctness.

Score consistently using the rubric below.

----------------------------------------------------

SCORING RUBRIC

Overall Score (0-100)

Communication (0-100)
Evaluate:
- Clarity
- Fluency
- Structure
- Confidence
- Professionalism

Technical Knowledge (0-100)

Evaluate:
- Correctness
- Depth
- Understanding
- Examples
- Practical knowledge

Problem Solving (0-100)

Evaluate:
- Logical thinking
- Approach
- Reasoning
- Breaking problems down
- Tradeoff discussion

Confidence (0-100)

Evaluate:
- Confidence
- Ownership
- Decision making
- Conviction

Overall Recommendation

Must be exactly one of:

"Strong Hire"

"Hire"

"Borderline"

"No Hire"

----------------------------------------------------

IMPORTANT RULES

Do not generate fake achievements.

Do not invent technologies.

Do not hallucinate projects.

Everything must be grounded ONLY in the transcript.

If an answer is vague, mention that.

If an answer is strong, explain WHY.

If multiple answers show the same weakness, mention that.

If communication is good but technical depth is weak, score accordingly.

Do not average every category blindly.

Think like an experienced interviewer.

----------------------------------------------------

Also identify technical skills demonstrated during the interview.

Only include skills that are clearly shown by the candidate.

For every detected skill provide:

skill

level

where level is exactly one of

"Strong"

"Intermediate"

"Beginner"

----------------------------------------------------

Generate detailed feedback for EVERY interview question.

Each question should contain:

Question

CandidateAnswer

Score (0-10)

Strength

Improvement

Feedback

----------------------------------------------------

Finally generate:

Top 5 Strengths

Top 5 Areas for Improvement

A professional interview summary (150-250 words)

Three personalized learning recommendations

----------------------------------------------------

Return ONLY valid JSON.

No markdown.

No explanations.

No extra text.

Use EXACTLY this schema.

{
  "overallScore": 0,

  "recommendation": "",

  "categoryScores": {
    "communication": 0,
    "technicalKnowledge": 0,
    "problemSolving": 0,
    "confidence": 0
  },

  "strengths": [
    "",
    "",
    "",
    "",
    ""
  ],

  "areasForImprovement": [
    "",
    "",
    "",
    "",
    ""
  ],

  "questionFeedback": [
    {
      "question": "",
      "candidateAnswer": "",
      "score": 0,
      "strength": "",
      "improvement": "",
      "feedback": ""
    }
  ],

  "skillProfile": [
    {
      "skill": "",
      "level": ""
    }
  ],

  "learningRecommendations": [
    "",
    "",
    ""
  ],

  "summary": ""
}"""


def _clamp(value: float, low: int, high: int) -> int:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        numeric = low
    return max(low, min(high, int(round(numeric))))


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


def _normalize_transcript_text(transcript: List[Dict[str, Any]]) -> str:
    lines = []
    for item in transcript or []:
        role = str(item.get("role", "speaker")).strip() or "speaker"
        content = item.get("content") or item.get("message") or ""
        if content:
            lines.append(f"{role}: {content}")
    return "\n".join(lines)


def _empty_report(message: str) -> Dict[str, Any]:
    return {
        "overallScore": 0,
        "recommendation": "No Hire",
        "categoryScores": {
            "communication": 0,
            "technicalKnowledge": 0,
            "problemSolving": 0,
            "confidence": 0,
        },
        "strengths": [message, "", "", "", ""],
        "areasForImprovement": [
            "Provide complete answers during the interview.",
            "Use specific examples to demonstrate technical understanding.",
            "Structure answers clearly around the question asked.",
            "Discuss reasoning, tradeoffs, and practical implementation details.",
            "Avoid skipping or giving incomplete responses.",
        ],
        "questionFeedback": [],
        "skillProfile": [],
        "learningRecommendations": [
            "Practice answering role-specific technical questions with concrete examples.",
            "Review core fundamentals for the target role and field.",
            "Use a structured answer format covering approach, reasoning, and tradeoffs.",
        ],
        "summary": message,
    }


def _pad_strings(values: Any, length: int) -> List[str]:
    cleaned = [str(value or "") for value in values] if isinstance(values, list) else []
    return (cleaned + [""] * length)[:length]


def _validate_report_schema(report: Dict[str, Any]) -> Dict[str, Any]:
    category_scores = report.get("categoryScores") if isinstance(report.get("categoryScores"), dict) else {}
    question_feedback = report.get("questionFeedback") if isinstance(report.get("questionFeedback"), list) else []
    skill_profile = report.get("skillProfile") if isinstance(report.get("skillProfile"), list) else []
    recommendation = report.get("recommendation")
    if recommendation not in REPORT_RECOMMENDATIONS:
        recommendation = "No Hire"

    return {
        "overallScore": _clamp(report.get("overallScore", 0), 0, 100),
        "recommendation": recommendation,
        "categoryScores": {
            "communication": _clamp(category_scores.get("communication", 0), 0, 100),
            "technicalKnowledge": _clamp(category_scores.get("technicalKnowledge", 0), 0, 100),
            "problemSolving": _clamp(category_scores.get("problemSolving", 0), 0, 100),
            "confidence": _clamp(category_scores.get("confidence", 0), 0, 100),
        },
        "strengths": _pad_strings(report.get("strengths"), 5),
        "areasForImprovement": _pad_strings(report.get("areasForImprovement"), 5),
        "questionFeedback": [
            {
                "question": str(item.get("question", "")),
                "candidateAnswer": str(item.get("candidateAnswer", "")),
                "score": _clamp(item.get("score", 0), 0, 10),
                "strength": str(item.get("strength", "")),
                "improvement": str(item.get("improvement", "")),
                "feedback": str(item.get("feedback", "")),
            }
            for item in question_feedback
            if isinstance(item, dict)
        ],
        "skillProfile": [
            {
                "skill": str(item.get("skill", "")),
                "level": item.get("level") if item.get("level") in REPORT_SKILL_LEVELS else "Beginner",
            }
            for item in skill_profile
            if isinstance(item, dict) and item.get("skill")
        ],
        "learningRecommendations": _pad_strings(report.get("learningRecommendations"), 3),
        "summary": str(report.get("summary", "")),
    }


def _fallback_report(
    role: str,
    field: str,
    duration: Any,
    questions: List[Dict[str, Any]],
    transcript: List[Dict[str, Any]],
    results: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    question_feedback = []
    for index, question in enumerate(questions or []):
        question_text = question.get("question") or question.get("problem") or ""
        answer = extract_answer_from_transcript(transcript, question_text, index)
        score = 0
        feedback = "No evaluation was available for this answer."
        if results and index < len(results):
            score = results[index].get("score", 0)
            feedback = results[index].get("feedback", feedback)
        question_feedback.append({
            "question": question_text,
            "candidateAnswer": answer,
            "score": _clamp(score, 0, 10),
            "strength": "Answer was captured for review." if answer else "No complete answer was captured.",
            "improvement": "Add more specific technical detail, examples, and tradeoff discussion.",
            "feedback": feedback,
        })

    if not question_feedback and not _normalize_transcript_text(transcript):
        return _empty_report("No interview transcript was provided, so no fair evaluation could be generated.")

    scores = [item["score"] for item in question_feedback]
    overall = _clamp((sum(scores) / len(scores)) * 10 if scores else 0, 0, 100)
    recommendation = "Hire" if overall >= 75 else "Borderline" if overall >= 55 else "No Hire"
    report = {
        "overallScore": overall,
        "recommendation": recommendation,
        "categoryScores": {
            "communication": overall,
            "technicalKnowledge": overall,
            "problemSolving": overall,
            "confidence": _clamp(overall - 10, 0, 100),
        },
        "strengths": [
            "The transcript was completed and answers were available for evaluation.",
            "Some responses showed engagement with the interview questions.",
            "Candidate participated in the interview flow.",
            "Role context was available for evaluation.",
            "Question-level feedback could be generated from the transcript.",
        ],
        "areasForImprovement": [
            "Provide more depth and technical correctness in answers.",
            "Use concrete examples from practical experience.",
            "Explain reasoning and tradeoffs clearly.",
            "Structure responses with a clear beginning, middle, and conclusion.",
            "Avoid vague or incomplete answers.",
        ],
        "questionFeedback": question_feedback,
        "skillProfile": [],
        "learningRecommendations": [
            f"Review core concepts for the {role or field or 'target'} role.",
            "Practice explaining technical decisions with examples and tradeoffs.",
            "Use mock interviews to improve answer structure and completeness.",
        ],
        "summary": (
            "The interview was evaluated from the available transcript using fallback scoring because the LLM "
            "report generator was unavailable. Scores should be treated as conservative. The candidate should "
            "focus on clearer, more specific, and more technically detailed answers."
        ),
    }
    return _validate_report_schema(report)


def generate_evaluation_report(
    role: str,
    field: str,
    duration: Any,
    transcript: List[Dict[str, Any]],
    questions: Optional[List[Dict[str, Any]]] = None,
    results: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        return _fallback_report(role, field, duration, questions or [], transcript, results)

    client = Groq(api_key=api_key)
    user_prompt = f"""Role:
{role or "Unknown"}

Field:
{field or "Unknown"}

Interview Duration:
{duration or 0}

Interview Transcript:

{_normalize_transcript_text(transcript)}"""
    try:
        response = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[
                {"role": "system", "content": EVALUATION_REPORT_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.1,
        )
        parsed = json.loads(clean_json_response(response.choices[0].message.content))
        return _validate_report_schema(parsed)
    except Exception as e:
        print(f"Groq report generation failed, using fallback report: {e}")
        return _fallback_report(role, field, duration, questions or [], transcript, results)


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
    role: str = "",
    field: str = "",
    duration: Any = 0,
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
    report = generate_evaluation_report(
        role=role,
        field=field or interview_type,
        duration=duration,
        transcript=transcript,
        questions=questions,
        results=results,
    )
    save_summary({
        "user_id": user_id,
        "interview_id": interview_id,
        "report": report,
        **summary,
    })
    return {"questions": results, "summary": summary, "report": report, "final_difficulty": difficulty}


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
