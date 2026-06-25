import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

# Load environment variables from .env
load_dotenv()

from routers.resume import router as resume_router
from routers.interview import router as interview_router
from routers.evaluation import router as evaluation_router

app = FastAPI(
    title="MIT Interview Bot AI Engine",
    description="Zero-latency dynamic voice technical interview system built using FastAPI, Groq LLM, and VAPI.",
    version="1.0.0"
)

# Set up CORS middleware to allow connection from the Next.js frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allows all origins (e.g. localhost:3000, 3001, etc.)
    allow_credentials=True,
    allow_methods=["*"],  # Allows all HTTP methods (GET, POST, OPTIONS, etc.)
    allow_headers=["*"],  # Allows all headers
)

# Register routers
app.include_router(resume_router, prefix="/resume", tags=["Resume"])
app.include_router(interview_router, prefix="/interview", tags=["Interview"])
app.include_router(evaluation_router, prefix="/evaluation", tags=["Evaluation"])

@app.get("/", tags=["Health"])
async def root():
    """
    Base health check endpoint.
    """
    return {
        "status": "ok",
        "service": "ai-engine"
    }

@app.post("/", tags=["Health"])
async def root_post():
    """
    Catch-all POST for VAPI webhooks sent to the root path.
    """
    print("\n[WARNING] Received a POST request at the root path (/).")
    print("          It looks like VAPI is sending webhooks to the wrong URL.")
    print("          Please update your VAPI Assistant Server URL to append '/interview/transcript'")
    print("          e.g., https://your-ngrok-url.ngrok-free.app/interview/transcript\n")
    return {
        "success": False,
        "data": None,
        "error": "Webhooks must be sent to /interview/transcript, not the root path (/)."
    }

if __name__ == "__main__":
    import uvicorn
    # Start the server on port 8000
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
