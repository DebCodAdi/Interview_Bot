import os
import shutil
import json
from fastapi.testclient import TestClient
from main import app
from services.session_store import session_db

client = TestClient(app)

def run_tests():
    print("==================================================")
    print("STARTING FASTAPI ENDPOINTS TESTS (TestClient)")
    print("==================================================")
    
    # ------------------------------------------------
    # TEST 1: Health Check
    # ------------------------------------------------
    print("\n[Test 1] GET / (Health Check)...")
    res = client.get("/")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["service"] == "ai-engine"
    print("[OK] Health Check Passed:", data)
    
    # ------------------------------------------------
    # TEST 2: Supported Roles
    # ------------------------------------------------
    print("\n[Test 2] GET /resume/roles...")
    res = client.get("/resume/roles")
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert "Software Engineer" in data["data"]["roles"]
    assert "Data Engineer" in data["data"]["roles"]
    print("[OK] Supported Roles Passed:", data["data"]["roles"])
    
    # ------------------------------------------------
    # TEST 3: Resume Upload (using a real PDF from Downloads if available)
    # ------------------------------------------------
    print("\n[Test 3] POST /resume/upload...")
    downloads_pdf_win = "C:\\Users\\adity\\Downloads\\AdiRes12.pdf"
    downloads_pdf_linux = "/home/aditya/Downloads/AdiRes12.pdf"
    ruhani_pdf_win = "C:\\Users\\adity\\VMWork\\Ruhani Sachdeva.pdf"
    ruhani_pdf_linux = "/home/aditya/VMWork/Ruhani Sachdeva.pdf"
    ruhani_pdf_rel = "../Ruhani Sachdeva.pdf"
    local_pdf = "test_resume.pdf"
    
    # Resolve the path dynamically based on OS and availability
    pdf_paths = [
        ruhani_pdf_rel,
        ruhani_pdf_win,
        ruhani_pdf_linux,
        downloads_pdf_win,
        downloads_pdf_linux
    ]
    
    downloads_pdf = None
    for path in pdf_paths:
        if os.path.exists(path):
            downloads_pdf = path
            break
        
    # Copy file if it exists, otherwise create a minimal mock PDF file structure
    if downloads_pdf:
        print(f"Copying real resume PDF from {downloads_pdf}...")
        shutil.copy(downloads_pdf, local_pdf)
    else:
        print("Real PDF not found in Downloads. Creating a mock minimal PDF file...")
        # Write minimal valid PDF headers
        with open(local_pdf, "wb") as f:
            f.write(b"%PDF-1.4\n1 0 obj\n<<\n/Type /Catalog\n/Pages 2 0 R\n>>\nendobj\n2 0 obj\n<<\n/Type /Pages\n/Kids [3 0 R]\n/Count 1\n>>\nendobj\n3 0 obj\n<<\n/Type /Page\n/Parent 2 0 R\n/Resources << >>\n/Contents 4 0 R\n>>\nendobj\n4 0 obj\n<< /Length 52 >>\nstream\nBT /F1 12 Tf 72 712 Td (Aditya Kumar - Python Developer Resume) Tj ET\nendstream\nendobj\nxref\n0 5\n0000000000 65535 f\n0000000009 00000 n\n0000000058 00000 n\n0000000115 00000 n\n0000000201 00000 n\ntrailer\n<<\n/Size 5\n/Root 1 0 R\n>>\nstartxref\n0\n%%EOF\n")
            
    try:
        with open(local_pdf, "rb") as f:
            res = client.post(
                "/resume/upload",
                files={"file": (local_pdf, f, "application/pdf")},
                data={"role": "Data Engineer"}
            )
            
        assert res.status_code == 200
        data = res.json()
        if not data["success"]:
            print("ERROR: Resume upload failed. Response:")
            print(json.dumps(data, indent=2))
            print("\nTIP: If text extraction failed on the mock PDF, please place any real technical PDF resume")
            print("     named 'test_resume.pdf' in this folder and run tests again.")
        assert data["success"] is True
        session_key = data["data"]["session_key"]
        candidate_name = data["data"]["candidate_name"]
        assert session_key is not None
        print(f"[OK] Resume Upload Passed. Session Key: {session_key}, Candidate: {candidate_name}")
        
        # Verify it was added to in-memory session_db
        assert session_key in session_db
        print("[OK] Session Cached in session_db:", list(session_db.keys()))
        
        # ------------------------------------------------
        # TEST 4: Start Interview Call
        # ------------------------------------------------
        print("\n[Test 4] POST /interview/start...")
        start_payload = {
            "role": "Data Engineer",
            "duration_mins": 5,
            "resume_session_key": session_key
        }
        res = client.post("/interview/start", json=start_payload)
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is True
        call_id = data["data"]["call_id"]
        status = data["data"]["status"]
        assert call_id is not None
        print(f"[OK] Start Interview Passed. Call ID: {call_id}, Status: {status}")
        
        # Verify the prompt builder compiled the prompt successfully
        system_prompt = data["data"]["system_prompt"]
        assert "SESSION BRIEF" in system_prompt
        assert "DYNAMIC QUESTIONING ENGINE" in system_prompt
        print("[OK] System Prompt Compiled Successfully (Length:", len(system_prompt), ")")
        
        # ------------------------------------------------
        # TEST 5: Get Coding Question
        # ------------------------------------------------
        print("\n[Test 5] GET /interview/coding-question...")
        res = client.get(f"/interview/coding-question?role=Data+Engineer&resume_session_key={session_key}")
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is True
        assert "problem" in data["data"]
        assert len(data["data"]["test_cases"]) >= 2
        print("[OK] Coding Question Retrieve Passed. Problem statement:")
        print("  ", data["data"]["problem"][:100] + "...")
        print("   Test Cases count:", len(data["data"]["test_cases"]))
        
        # ------------------------------------------------
        # TEST 6: Save Transcript (VAPI Webhook Event Simulate)
        # ------------------------------------------------
        print("\n[Test 6] POST /interview/transcript (Simulate VAPI End-Of-Call Webhook)...")
        webhook_payload = {
            "message": {
                "type": "end-of-call-report",
                "call": {
                    "id": call_id,
                    "duration": 150,
                    "metadata": {
                        "role": "Data Engineer",
                        "resume_session_key": session_key
                    }
                },
                "artifact": {
                    "transcript": "Hello, welcome. Thank you.",
                    "messages": [
                        {"role": "assistant", "message": "What is partition skew?"},
                        {"role": "user", "message": "It is when one partition has way more data than others."}
                    ]
                },
                "timestamp": "2026-06-12T17:40:00Z"
            }
        }
        res = client.post("/interview/transcript", json=webhook_payload)
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is True
        assert data["data"]["saved"] is True
        print(f"[OK] Webhook Transcript Save Passed for Call ID: {call_id}")
        
        # Verify file exists on disk
        transcript_file = f"storage/transcripts/{call_id}.json"
        assert os.path.exists(transcript_file)
        print("[OK] Transcript File saved to disk at:", transcript_file)
        
        # ------------------------------------------------
        # TEST 7: Save Transcript (Manual Direct Post)
        # ------------------------------------------------
        print("\n[Test 7] POST /interview/transcript (Manual Direct Post)...")
        manual_payload = {
            "call_id": "manual-test-call-999",
            "role": "Software Engineer",
            "duration": 90,
            "timestamp": "2026-06-12T17:45:00Z",
            "transcript": [
                {"role": "interviewer", "content": "Tell me about memory leaks."},
                {"role": "candidate", "content": "Closures holding references can cause them."}
            ]
        }
        res = client.post("/interview/transcript", json=manual_payload)
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is True
        print("[OK] Manual Transcript Save Passed.")
        
        # ------------------------------------------------
        # TEST 8: Fetch Transcript
        # ------------------------------------------------
        print("\n[Test 8] GET /interview/transcript/{call_id}...")
        res = client.get(f"/interview/transcript/{call_id}")
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is True
        assert data["data"]["call_id"] == call_id
        assert data["data"]["role"] == "Data Engineer"
        assert len(data["data"]["transcript"]) == 2
        assert data["data"]["transcript"][1]["role"] == "candidate"
        print("[OK] Fetch Transcript Passed. Content verified.")
        
        # Test 404
        res = client.get("/interview/transcript/non-existent-id")
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is False
        assert "not found" in data["error"].lower()
        print("[OK] Fetch Transcript 404 Handling Passed.")
        
    finally:
        # Cleanup local test files
        if os.path.exists(local_pdf):
            os.remove(local_pdf)
            
    print("\n==================================================")
    print("ALL TESTS COMPLETED SUCCESSFULLY!")
    print("==================================================")

if __name__ == "__main__":
    run_tests()
