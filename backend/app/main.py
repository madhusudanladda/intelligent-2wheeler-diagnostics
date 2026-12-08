import os
import sqlite3
import json
from datetime import datetime
from typing import List, Optional
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

app = FastAPI(title="Intelligent 2-Wheeler Diagnostic Studio")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DB_PATH = "diagnostics.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS diagnostic_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            vehicle_name TEXT,
            odo_km INTEGER,
            powertrain TEXT,
            complaints TEXT,
            last_work TEXT,
            result_json TEXT,
            created_at TEXT
        )
    """)
    conn.commit()
    conn.close()

init_db()

# Request & Response Schemas
class DiagnosticRequest(BaseModel):
    vehicle_name: str
    powertrain_type: str = "ICE BS6"
    current_odometer_km: int
    last_work_done: Optional[str] = ""
    complaints: Optional[str] = ""

class TestCaseItem(BaseModel):
    test_id: str = Field(description="Unique code e.g. TC-01")
    component: str = Field(description="Specific part being inspected")
    priority: str = Field(description="CRITICAL, HIGH, ROUTINE, or VERIFY_RECENT_WORK")
    reason: str = Field(description="Explicit reason linking to complaint or running km")
    inspection_steps: List[str] = Field(description="Step by step mechanical/electrical actions")
    expected_benchmark: str = Field(description="Exact measurable specs: mm, voltage, bar, PSI")
    pass_criteria: str = Field(description="Condition for Pass")
    fail_action: str = Field(description="Replace, Clean, or Adjust")

class DiagnosticResponse(BaseModel):
    vehicle_summary: str
    total_tests: int
    test_cases: List[TestCaseItem]

@app.post("/api/v1/diagnose", response_model=DiagnosticResponse)
def diagnose_vehicle(req: DiagnosticRequest):
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key or "your-actual" in api_key:
        raise HTTPException(status_code=500, detail="OPENAI_API_KEY is missing or invalid in .env")

    client = OpenAI(api_key=api_key)
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    system_prompt = """
    You are an expert Indian 2-Wheeler Master Diagnostic Specialist.
    Generate 3 to 5 highly specific, measurable diagnostic test cases.

    Rules:
    1. If user entered a specific complaint (e.g. 'head lamp is off', 'starting trouble', 'low mileage'):
       AT LEAST 2 test cases MUST directly troubleshoot that complaint (switches, voltage drop, continuity, pressure).
    2. NEVER use vague filler like 'refer to service manual'. Provide actual numerical engineering values (e.g. 0.7-0.8 mm gap, 12.4V-12.8V resting, 2.9-3.2 bar, 12V 35/35W).
    3. Respect last work done: If an item was replaced recently (< 1500 km), mark priority as VERIFY_RECENT_WORK and test fitment rather than replacing.
    """

    user_content = json.dumps({
        "vehicle": req.vehicle_name,
        "powertrain": req.powertrain_type,
        "odometer_km": req.current_odometer_km,
        "last_service_notes": req.last_work_done,
        "reported_complaints": req.complaints
    })

    try:
        completion = client.beta.chat.completions.parse(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content}
            ],
            response_format=DiagnosticResponse
        )
        parsed_result = completion.choices[0].message.parsed

        # Save record to SQLite
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO diagnostic_logs (vehicle_name, odo_km, powertrain, complaints, last_work, result_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            req.vehicle_name,
            req.current_odometer_km,
            req.powertrain_type,
            req.complaints,
            req.last_work_done,
            json.dumps(parsed_result.model_dump()),
            datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ))
        conn.commit()
        conn.close()

        return parsed_result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/v1/history")
def get_history():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT id, vehicle_name, odo_km, complaints, created_at, result_json FROM diagnostic_logs ORDER BY id DESC LIMIT 5")
    rows = cursor.fetchall()
    conn.close()

    history = []
    for r in rows:
        history.append({
            "id": r[0],
            "vehicle_name": r[1],
            "odo_km": r[2],
            "complaints": r[3],
            "created_at": r[4],
            "data": json.loads(r[5])
        })
    return history