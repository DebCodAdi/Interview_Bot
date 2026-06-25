import os
import re
import json
import PyPDF2
from groq import Groq
from typing import Dict, List, Any, Optional

def clean_json_response(raw_text: str) -> str:
    """
    Cleans markdown wrappers and extra text from LLM JSON responses.
    """
    # Remove markdown code blocks if present
    match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", raw_text)
    if match:
        cleaned = match.group(1).strip()
    else:
        cleaned = raw_text.strip()
    return cleaned

def extract_text(pdf_path: str) -> str:
    """
    Extracts text from a local PDF file path using PyPDF2.
    """
    text = ""
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"PDF file not found at: {pdf_path}")
        
    with open(pdf_path, "rb") as f:
        reader = PyPDF2.PdfReader(f)
        for page_num in range(len(reader.pages)):
            page = reader.pages[page_num]
            page_text = page.extract_text()
            if page_text:
                text += page_text + "\n"
                
    # Clean up double whitespace and normalize line endings
    text = re.sub(r"\n+", "\n", text)
    text = re.sub(r" +", " ", text)
    return text.strip()

def analyse_resume(resume_text: str, role: str) -> Dict[str, Any]:
    """
    Sends the resume text to Groq (llama-3.3-70b-versatile) to analyze candidate experience.
    """
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise ValueError("GROQ_API_KEY is not set in environment variables.")
        
    client = Groq(api_key=api_key)
    
    prompt = f"""You are analysing a resume for a technical interview.
Role the candidate is applying for: {role}

Resume content:
{resume_text}

Extract and return ONLY this JSON structure, no conversation, no markdown blocks, no leading/trailing text:
{{
  "candidate_name": "full name",
  "key_skills": ["skill1", "skill2"],
  "experience_years": 2,
  "notable_projects": [
    {{
      "name": "project name",
      "tech_stack": ["tech1", "tech2"],
      "description": "one sentence"
    }}
  ],
  "education": "degree and college",
  "resume_summary": "3 sentence profile summary",
  "strong_areas": ["area1", "area2"],
  "weak_areas_to_probe": ["area1", "area2"]
}}"""

    response = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[
            {"role": "system", "content": "You are a specialized data extractor. Always output strict valid JSON."},
            {"role": "user", "content": prompt}
        ],
        temperature=0.1
    )
    
    raw_content = response.choices[0].message.content
    cleaned_json = clean_json_response(raw_content)
    
    try:
        return json.loads(cleaned_json)
    except json.JSONDecodeError as e:
        print(f"JSON Decode Error in analyse_resume: {e}. Raw content: {raw_content}")
        # Fallback dictionary
        return {
            "candidate_name": "Candidate Name",
            "key_skills": [],
            "experience_years": 0,
            "notable_projects": [],
            "education": "Unknown",
            "resume_summary": "Resume parsed with fallback due to JSON decoding error.",
            "strong_areas": [],
            "weak_areas_to_probe": []
        }

def _normalize_text(text: str) -> str:
    return re.sub(r"\W+", "", (text or "").lower())

def _question_overlaps_preset(question: Dict[str, Any], preset_concepts: Optional[List[str]]) -> bool:
    if not preset_concepts:
        return False
    question_concepts = [str(c).lower() for c in question.get("concepts", [])]
    concept_set = {str(c).lower() for c in preset_concepts}
    return any(concept in concept_set for concept in question_concepts)

def _fallback_resume_questions(resume_analysis: Dict[str, Any], role: str) -> List[Dict[str, Any]]:
    skills = resume_analysis.get("key_skills") or ["core technical skills"]
    projects = resume_analysis.get("notable_projects") or []
    project_name = projects[0].get("name") if projects and isinstance(projects[0], dict) else "your most relevant project"
    templates = [
        ("resume_001", 3, f"Walk me through how you used {skills[0]} in a real {role} project.", skills[0]),
        ("resume_002", 4, f"What tradeoffs did you make in {project_name}, and what would you improve now?", project_name),
        ("resume_003", 5, f"How would you debug a production issue in a system using {skills[min(1, len(skills)-1)]}?", skills[min(1, len(skills)-1)]),
        ("resume_004", 6, f"Describe a design decision from your resume where scalability or reliability mattered.", "scalability"),
        ("resume_005", 7, f"If you had to extend {project_name} for 10x more users, what architecture changes would you make?", "architecture"),
    ]
    return [
        {
            "id": q_id,
            "difficulty": difficulty,
            "question": question,
            "based_on": based_on,
            "concepts": [str(based_on)],
            "follow_up_hints": ["Probe for specifics", "Ask for tradeoffs"],
        }
        for q_id, difficulty, question, based_on in templates
    ]

def _filter_resume_questions(
    questions: List[Dict[str, Any]],
    asked_resume_questions: Optional[List[str]],
    preset_concepts: Optional[List[str]],
) -> List[Dict[str, Any]]:
    asked = {_normalize_text(text) for text in (asked_resume_questions or []) if text}
    filtered = []
    seen = set()
    for question in questions:
        text = question.get("question", "")
        normalized = _normalize_text(text)
        if not text or normalized in seen or normalized in asked:
            continue
        if _question_overlaps_preset(question, preset_concepts):
            continue
        seen.add(normalized)
        filtered.append(question)
    return filtered

def generate_resume_questions(
    resume_analysis: Dict[str, Any],
    role: str,
    asked_resume_questions: Optional[List[str]] = None,
    preset_concepts: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Generates 5 technical questions based on the candidate's specific resume analysis.
    """
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise ValueError("GROQ_API_KEY is not set in environment variables.")
        
    client = Groq(api_key=api_key)
    
    prompt = f"""You are a senior technical interviewer preparing questions for a {role} candidate.

Candidate profile:
{json.dumps(resume_analysis, indent=2)}

Generate exactly 5 technical questions based on their specific resume.

Rules:
- Tie questions directly to their skills and projects
- Start at difficulty 3 and increase to difficulty 8
- Probe areas they claimed expertise in
- Include one question about a specific project they listed
- Include one question about their strongest skill
- Do not repeat or closely paraphrase any of these previously asked resume questions:
{json.dumps(asked_resume_questions or [], indent=2)}
- Avoid focusing on these preset-question concepts unless unavoidable:
{json.dumps(preset_concepts or [], indent=2)}

Return ONLY this JSON array structure, no extra text, no conversation, no markdown blocks:
[
  {{
    "id": "resume_001",
    "difficulty": 3,
    "question": "question text",
    "based_on": "which part of resume",
    "concepts": ["concept1", "concept2"],
    "follow_up_hints": [
      "follow up direction 1",
      "follow up direction 2"
    ]
  }}
]"""

    response = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[
            {"role": "system", "content": "You are a senior technical interviewer. Always output strict valid JSON array."},
            {"role": "user", "content": prompt}
        ],
        temperature=0.3
    )
    
    raw_content = response.choices[0].message.content
    cleaned_json = clean_json_response(raw_content)
    
    try:
        generated = json.loads(cleaned_json)
    except json.JSONDecodeError as e:
        print(f"JSON Decode Error in generate_resume_questions: {e}. Raw content: {raw_content}")
        generated = []

    filtered = _filter_resume_questions(generated, asked_resume_questions, preset_concepts)
    if len(filtered) >= 5:
        return filtered[:5]

    fallback = _filter_resume_questions(_fallback_resume_questions(resume_analysis, role), asked_resume_questions, preset_concepts)
    combined = filtered + [q for q in fallback if _normalize_text(q.get("question", "")) not in {_normalize_text(item.get("question", "")) for item in filtered}]
    if not combined:
        combined = _fallback_resume_questions(resume_analysis, role)
    return combined[:5]

ROLE_BENCHMARKS = {
    "Software Engineer": {
        "required_skills": ["Python", "Data Structures", "Algorithms", "System Design"],
        "required_tools": ["Git"],
        "preferred_skills": ["Databases", "Cloud", "Testing"],
        "preferred_tools": ["Docker", "CI/CD"],
    },
    "Data Engineer": {
        "required_skills": ["SQL", "Data Modeling", "ETL", "Python"],
        "required_tools": ["Spark", "Airflow", "Git"],
        "preferred_skills": ["Streaming", "Data Warehousing"],
        "preferred_tools": ["Kafka", "dbt"],
    },
    "Machine Learning Engineer": {
        "required_skills": ["Machine Learning", "Python", "Model Evaluation", "Statistics"],
        "required_tools": ["TensorFlow", "PyTorch", "Git"],
        "preferred_skills": ["MLOps", "Feature Engineering"],
        "preferred_tools": ["MLflow", "Docker"],
    },
    "Full Stack Developer": {
        "required_skills": ["React", "APIs", "Databases", "JavaScript"],
        "required_tools": ["Git", "Node.js"],
        "preferred_skills": ["Testing", "System Design"],
        "preferred_tools": ["Docker", "Next.js"],
    },
}

def calculate_readiness(resume_analysis: Dict[str, Any], role: str) -> Dict[str, Any]:
    benchmark = ROLE_BENCHMARKS.get(role, ROLE_BENCHMARKS["Software Engineer"])
    candidate_terms = {str(item).lower() for item in resume_analysis.get("key_skills", [])}
    for project in resume_analysis.get("notable_projects", []):
        if isinstance(project, dict):
            candidate_terms.update(str(item).lower() for item in project.get("tech_stack", []))

    def match_score(items: List[str]) -> float:
        if not items:
            return 1.0
        return sum(1 for item in items if item.lower() in candidate_terms) / len(items)

    score = (
        match_score(benchmark["required_skills"]) * 50
        + match_score(benchmark["required_tools"]) * 20
        + match_score(benchmark["preferred_skills"]) * 15
        + match_score(benchmark["preferred_tools"]) * 15
    )
    return {
        "readiness_score": round(score),
        "benchmark": benchmark,
    }

def generate_coding_question(resume_analysis: Dict[str, Any], role: str) -> Dict[str, Any]:
    """
    Generates exactly 1 coding problem relevant to the candidate's profile.
    """
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise ValueError("GROQ_API_KEY is not set in environment variables.")
        
    client = Groq(api_key=api_key)
    
    prompt = f"""You are a senior technical interviewer preparing a coding challenge for a {role} candidate.

Candidate profile:
{json.dumps(resume_analysis, indent=2)}

Generate exactly 1 coding problem relevant to {role}.

Rules:
- Problem should be solvable in 10-15 minutes
- Tie it to their tech stack if possible
- Include 2 clear examples
- Include 3 test cases with exact inputs and outputs
- Difficulty should match their experience level

Return ONLY this JSON structure, no extra text, no conversation, no markdown blocks:
{{
  "id": "coding_groq_001",
  "difficulty": 5,
  "problem": "full problem statement",
  "examples": [
    {{ "input": "example input", "output": "example output" }}
  ],
  "test_cases": [
    {{ "input": "test 1 input", "expected_output": "test 1 output" }},
    {{ "input": "test 2 input", "expected_output": "test 2 output" }},
    {{ "input": "test 3 input", "expected_output": "test 3 output" }}
  ],
  "concepts": ["concept1", "concept2"],
  "language_options": ["python", "java", "cpp"]
}}"""

    response = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[
            {"role": "system", "content": "You are a senior technical interviewer. Always output strict valid JSON."},
            {"role": "user", "content": prompt}
        ],
        temperature=0.3
    )
    
    raw_content = response.choices[0].message.content
    cleaned_json = clean_json_response(raw_content)
    
    try:
        return json.loads(cleaned_json)
    except json.JSONDecodeError as e:
        print(f"JSON Decode Error in generate_coding_question: {e}. Raw content: {raw_content}")
        # Return a simple fallback coding question
        return {
            "id": "coding_fallback_001",
            "difficulty": 5,
            "problem": "Given an array of integers, write a function to reverse the array in place.",
            "examples": [
                { "input": "[1, 2, 3]", "output": "[3, 2, 1]" }
            ],
            "test_cases": [
                { "input": "[1,2,3]", "expected_output": "[3,2,1]" },
                { "input": "[5,4]", "expected_output": "[4,5]" }
            ],
            "concepts": ["Arrays"],
            "language_options": ["python", "java", "cpp"]
        }
