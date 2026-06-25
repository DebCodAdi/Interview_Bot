# AI Interview Bot Backend

AI Interview Bot Backend is a Python/FastAPI interview engine for running resume-aware technical and mock interview flows. It can analyze candidate resumes, combine resume-specific questions with preset role questions, generate interview prompts, accept transcripts, evaluate answers, and return interview summaries.

The current backend supports the existing local resume-upload flow and the newer Supabase-backed flow from the implementation plan. Supabase can be used for saved resume text, preset questions, per-question evaluations, and interview summaries. Local `questions.json` remains available as a fallback question bank.

## Tech Stack

- Python
- FastAPI
- Uvicorn
- Pydantic
- python-dotenv
- Groq Python SDK for LLM-powered resume analysis, question generation, evaluation, and optional code review
- Supabase Python SDK for optional database integration
- httpx for outbound HTTP calls
- python-multipart for file uploads
- PyPDF2 for resume PDF text extraction

See [requirements.txt](requirements.txt) for the exact dependency list.

## Folder Structure

```text
.
├── main.py                         # FastAPI app setup, CORS, router registration, health endpoints
├── routers/
│   ├── resume.py                   # Resume roles and PDF upload endpoints
│   ├── interview.py                # Interview start, coding question, transcript endpoints
│   └── evaluation.py               # Evaluation history/detail endpoints
├── services/
│   ├── resume_service.py           # PDF extraction, resume analysis, resume questions, readiness scoring
│   ├── question_loader.py          # Supabase/local preset question loading
│   ├── prompt_builder.py           # System prompt construction
│   ├── evaluator.py                # Transcript evaluation, scoring, summaries, skill tracking
│   ├── supabase_service.py         # Supabase helper functions
│   ├── session_store.py            # In-memory interview/session state
│   └── vapi_service.py             # Optional VAPI call helper
├── schemas/
│   └── interview.py                # Pydantic request schemas
├── questions.json                  # Local fallback preset/coding question bank
├── requirements.txt                # Python dependencies
├── .env.example                    # Environment variable template
└── test_endpoints.py               # Existing local endpoint smoke tests
```

## Environment Variables

Create a local `.env` file from `.env.example`.

```env
GROQ_API_KEY=
SUPABASE_URL=
SUPABASE_KEY=
```

The project also contains optional VAPI-related placeholders in `.env.example`:

```env
VAPI_PRIVATE_KEY=
VAPI_PUBLIC_KEY=
VAPI_ASSISTANT_ID=
```

Never hardcode real API keys in code. Do not push `.env` to GitHub. `.env` should remain listed in `.gitignore`.

## Setup Instructions

From the project root:

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --reload
```

If `python` is not available on PATH, use the Python executable installed on your machine. If `uvicorn` is not recognized after activation, run:

```powershell
python -m uvicorn main:app --reload
```

The backend runs by default at:

```text
http://127.0.0.1:8000
```

FastAPI docs are available at:

```text
http://127.0.0.1:8000/docs
```

## Supabase Setup

1. Create a Supabase project.
2. In the Supabase dashboard, copy the Project URL.
3. Copy the anon/public API key, or the service key only if your backend deployment requires privileged writes and is kept server-side.
4. Add these values to your local `.env`:

```env
SUPABASE_URL=
SUPABASE_KEY=
```

Required tables:

- `resumes`
- `preset_questions`
- `evaluations`
- `interview_summary`

Suggested columns:

```text
resumes
- user_id text primary key
- resume_text text

preset_questions
- id text primary key
- role text
- difficulty integer
- question text
- concepts text[]
- follow_up_hints text[]

evaluations
- id uuid, auto generated
- user_id text
- interview_id text
- question text
- user_answer text
- correct_answer text
- score integer
- feedback text

interview_summary
- id uuid, auto generated
- user_id text
- interview_id text
- overall_score integer
- communication integer
- technical integer
- problem_solving integer
- weaknesses text[]
- skill_profile jsonb, optional
- created_at timestamp
```

Resume rows should be created from actual end-user resume uploads in the product flow. Fake sample resumes are fine only for local testing. Raw transcripts should not be stored in Supabase unless intentionally required by the current app.

## API Endpoints

### `GET /`

Health check.

Sample response:

```json
{
  "status": "ok",
  "service": "ai-engine"
}
```

### `POST /`

Compatibility warning endpoint for VAPI webhooks accidentally sent to the root path.

Sample response:

```json
{
  "success": false,
  "data": null,
  "error": "Webhooks must be sent to /interview/transcript, not the root path (/)."
}
```

### `GET /resume/roles`

Returns supported resume/interview roles.

Sample response:

```json
{
  "success": true,
  "data": {
    "roles": [
      "Software Engineer",
      "Data Engineer",
      "Machine Learning Engineer",
      "Full Stack Developer"
    ]
  },
  "error": null
}
```

### `POST /resume/upload`

Uploads a PDF resume, extracts text, analyzes it, generates resume-specific questions, and stores the result in the in-memory session store.

Request type: `multipart/form-data`

Fields:

- `file`: PDF resume
- `role`: supported role name

Sample response:

```json
{
  "success": true,
  "data": {
    "session_key": "uuid-value",
    "candidate_name": "Candidate Name"
  },
  "error": null
}
```

Notes:

- Only PDF resumes are supported by this endpoint.
- Unsupported roles return a structured error response.
- This is the existing local/session-based flow.

### `POST /interview/start`

Starts/prepares an interview and returns the generated system prompt. This endpoint supports two flows:

- Existing local flow with `resume_session_key`
- Supabase-backed flow with `user_id`

Supabase-backed request body:

```json
{
  "user_id": "user_123",
  "role": "Data Engineer",
  "duration_mins": 5,
  "asked_preset_questions": [],
  "asked_resume_questions": [],
  "interview_type": "Technical Interview"
}
```

Existing local/session request body:

```json
{
  "resume_session_key": "uuid-from-resume-upload",
  "role": "Data Engineer",
  "duration_mins": 5
}
```

Sample response:

```json
{
  "success": true,
  "data": {
    "interview_id": "uuid-value",
    "call_id": "web-uuid-value",
    "status": "prepared",
    "system_prompt": "compiled prompt text",
    "max_duration_seconds": 300
  },
  "error": null
}
```

Notes/errors:

- If using the Supabase flow, `user_id` must map to a row in `resumes`.
- Missing resume returns `404`.
- Missing preset questions for a role returns `404`.
- Empty `asked_preset_questions` and `asked_resume_questions` arrays are valid for the first interview.
- The returned `interview_id` should be used when submitting transcripts for evaluation.

### `GET /interview/coding-question`

Returns the coding question assigned to a local resume session.

Query parameters:

- `role`
- `resume_session_key`

Example:

```text
GET /interview/coding-question?role=Data%20Engineer&resume_session_key=uuid-value
```

Sample response:

```json
{
  "success": true,
  "data": {
    "problem": "Problem statement",
    "examples": [],
    "test_cases": [],
    "language_options": ["python", "java", "cpp"]
  },
  "error": null
}
```

### `POST /interview/transcript`

Accepts transcript data. For the Supabase-backed flow, it evaluates the transcript and saves evaluation rows plus a summary. For the existing VAPI/local flow, it preserves the current disk-based transcript behavior.

Supabase-backed request body:

```json
{
  "user_id": "user_123",
  "interview_id": "uuid-from-interview-start",
  "transcript": [
    {
      "role": "assistant",
      "content": "What is partition skew?"
    },
    {
      "role": "user",
      "content": "It happens when one partition has much more data than others."
    }
  ]
}
```

Sample Supabase-backed response:

```json
{
  "success": true,
  "data": {
    "status": "evaluation complete",
    "interview_id": "uuid-from-interview-start",
    "summary": {
      "overall_score": 78,
      "communication": 7,
      "technical": 8,
      "problem_solving": 8,
      "weaknesses": []
    }
  },
  "error": null
}
```

Existing direct/local request body:

```json
{
  "call_id": "manual-call-id",
  "role": "Software Engineer",
  "duration": 90,
  "timestamp": "2026-06-12T17:45:00Z",
  "transcript": [
    {
      "role": "interviewer",
      "content": "Tell me about memory leaks."
    },
    {
      "role": "candidate",
      "content": "Closures holding references can cause them."
    }
  ]
}
```

Notes:

- Raw transcripts are not saved to Supabase by the Supabase-backed evaluation flow.
- The legacy local/direct flow still writes transcript JSON files under `storage/transcripts`.
- VAPI `end-of-call-report` webhook payloads are also supported.

### `GET /interview/transcript/{call_id}`

Fetches a locally saved transcript from the existing disk-based transcript flow.

Sample response:

```json
{
  "success": true,
  "data": {
    "call_id": "manual-call-id",
    "role": "Software Engineer",
    "duration": 90,
    "timestamp": "2026-06-12T17:45:00Z",
    "transcript": []
  },
  "error": null
}
```

### `GET /evaluation/{user_id}`

Returns all interview summaries for a user from Supabase.

Sample response:

```json
{
  "success": true,
  "data": [
    {
      "user_id": "user_123",
      "interview_id": "uuid-value",
      "overall_score": 82,
      "communication": 8,
      "technical": 8,
      "problem_solving": 9,
      "weaknesses": []
    }
  ],
  "error": null
}
```

Notes/errors:

- Returns `404` if no evaluations exist for the user.
- Returns `503` if Supabase is unavailable or misconfigured.

### `GET /evaluation/{user_id}/{interview_id}`

Returns one interview summary plus per-question evaluation details.

Sample response:

```json
{
  "success": true,
  "data": {
    "summary": {
      "user_id": "user_123",
      "interview_id": "uuid-value",
      "overall_score": 82
    },
    "questions": [
      {
        "question": "What is partition skew?",
        "user_answer": "It happens when one partition has more data.",
        "correct_answer": "A strong answer should explain uneven distribution and mitigation.",
        "score": 8,
        "feedback": "Good explanation; add mitigation details."
      }
    ]
  },
  "error": null
}
```

Notes/errors:

- Returns `404` if no summary or question details exist.
- Returns `503` if Supabase is unavailable or misconfigured.

## Interview Logic

Supported/planned interview modes from the logic sheet:

- Technical Interview
- HR Interview
- Behavioral Interview
- System Design Interview
- Mock Interview
- Answer Review Mode

Scoring categories differ by interview type. The evaluator uses weighted categories such as technical knowledge, communication, and problem solving. Skill tracking can also update areas such as Technical Knowledge, Problem Solving, Communication, Confidence, System Design, Architecture, React, TensorFlow, Machine Learning, and Databases.

The interview prompt also includes adaptive behavior: strong answers can increase difficulty, medium answers can continue normal progression, and weak answers can reduce difficulty or switch toward easier/foundational topics.

## Frontend Integration Notes

Frontend team: please set up WebRTC properly for real-time audio/video interview communication where required.

Frontend should:

- Pass `user_id` on Supabase-backed interview and evaluation requests.
- Pass empty arrays on the first interview:

```json
{
  "asked_preset_questions": [],
  "asked_resume_questions": []
}
```

- Store and track asked preset question IDs after interviews.
- Store and track asked resume question texts after interviews.
- Use the returned `interview_id` from `/interview/start` when submitting transcript/evaluation data.
- Handle `404` errors gracefully, especially missing resumes or missing evaluation history.
- Treat `system_prompt` as backend-generated interview instructions for the interviewer/voice agent.

## Local Testing

1. Start the backend:

```powershell
.venv\Scripts\activate
uvicorn main:app --reload
```

2. Open FastAPI docs:

```text
http://127.0.0.1:8000/docs
```

3. Test the health endpoint:

```powershell
curl http://127.0.0.1:8000/
```

4. Test roles:

```powershell
curl http://127.0.0.1:8000/resume/roles
```

5. Test Supabase connection if configured:

- Ensure `.env` contains `SUPABASE_URL` and `SUPABASE_KEY`.
- Ensure `resumes` has a row for the test `user_id`.
- Ensure `preset_questions` has rows for the requested role.
- Call `POST /interview/start` with `user_id`, `role`, and empty asked arrays.

6. Test transcript evaluation:

- Use the `interview_id` returned by `/interview/start`.
- Send `POST /interview/transcript` with `user_id`, `interview_id`, and transcript messages.
- Confirm rows are created in `evaluations` and `interview_summary`.

7. Test evaluation history:

```text
GET /evaluation/{user_id}
GET /evaluation/{user_id}/{interview_id}
```

The existing `test_endpoints.py` file can be used for local smoke testing of the legacy flow.

## Common Errors

### `ModuleNotFoundError`

Dependencies are missing or the virtual environment is not active.

```powershell
.venv\Scripts\activate
pip install -r requirements.txt
```

### Missing `.env`

Create `.env` locally from `.env.example`. Do not commit it.

### Missing Supabase Keys

If `SUPABASE_URL` or `SUPABASE_KEY` is missing, Supabase-backed endpoints will fail. Add the values to `.env` and restart the backend.

### Supabase Table Empty

If `resumes` or `preset_questions` has no matching rows, `/interview/start` may return `404`. Add the required resume row and preset questions for the requested role.

### Missing Resume Returns `404`

This is expected for the Supabase-backed start flow when no `resumes` row exists for the provided `user_id`. The frontend should prompt the user to upload or save a resume first.

### CORS Issues With Frontend

The backend currently allows all origins through FastAPI CORS middleware. If requests still fail, verify the frontend URL, browser console error, request method, and whether the backend is running on the expected port.

### `uvicorn` Not Recognized

Activate the virtual environment or run Uvicorn as a module:

```powershell
python -m uvicorn main:app --reload
```

## Developer Notes

- Do not push `.env`.
- Keep API keys in environment variables.
- Avoid breaking existing endpoint contracts.
- Add new features incrementally.
- Preserve the existing local/session flow unless intentionally migrating it.
- Do not store raw transcripts in Supabase unless the product explicitly requires it.
- Keep changes small, testable, and compatible with the current project structure.
