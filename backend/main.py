"""PhishSheild FastAPI backend: real URL-only ML inference."""
from __future__ import annotations
import json
import sqlite3
import uuid
from pathlib import Path
from typing import Optional
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
try:
    from .predict import load_model, predict_url
    from .ml_model import canonicalize_url, get_trusted_domain_match, get_brand_impersonation_match
except ImportError:
    from predict import load_model, predict_url
    from ml_model import canonicalize_url, get_trusted_domain_match, get_brand_impersonation_match

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "phishshield.db"

app = FastAPI(
    title="PhishSheild ML API",
    description="URL-only phishing detection using the trained PhishSheild Random Forest model.",
    version="3.0.0",
)
import os

frontend_origins = [
    origin.strip()
    for origin in os.getenv("FRONTEND_ORIGINS", "").split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        *frontend_origins,
    ],
    allow_origin_regex=r"chrome-extension://[a-p]{32}",
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)

class ScanRequest(BaseModel):
    url: str = Field(min_length=3, max_length=4096)

class FeedbackRequest(BaseModel):
    scan_id: str
    feedback: str
    notes: Optional[str] = None

def init_db() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS scans (
                id TEXT PRIMARY KEY,
                url TEXT NOT NULL,
                label TEXT NOT NULL,
                phishing_probability REAL NOT NULL,
                legitimate_probability REAL NOT NULL,
                features_json TEXT NOT NULL,
                shap_json TEXT,
                trusted_domain_match INTEGER NOT NULL DEFAULT 0,
                model_phishing_probability REAL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Migrate existing databases created before per-scan SHAP was added.
        columns = {row[1] for row in conn.execute("PRAGMA table_info(scans)").fetchall()}
        if "shap_json" not in columns:
            conn.execute("ALTER TABLE scans ADD COLUMN shap_json TEXT")
        if "trusted_domain_match" not in columns:
            conn.execute("ALTER TABLE scans ADD COLUMN trusted_domain_match INTEGER NOT NULL DEFAULT 0")
        if "model_phishing_probability" not in columns:
            conn.execute("ALTER TABLE scans ADD COLUMN model_phishing_probability REAL")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scan_id TEXT NOT NULL,
                feedback TEXT NOT NULL,
                notes TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(scan_id) REFERENCES scans(id)
            )
        """)

@app.on_event("startup")
def startup_event():
    init_db()

@app.get("/api/health")
def health_check():
    try:
        artifact = load_model()
        return {"status": "healthy", "model_loaded": True, "model": artifact.get("champion", "unknown")}
    except Exception as exc:
        return {"status": "degraded", "model_loaded": False, "error": str(exc)}

@app.get("/api/tech-stack")
def get_tech_stack():
    artifact = load_model()
    return {
        "layers": [
            {"layer": "Backend", "technology": "FastAPI", "details": "REST API for URL scanning"},
            {"layer": "Machine learning", "technology": artifact.get("champion", "Random Forest"), "details": "Trained URL-only classifier"},
            {"layer": "Database", "technology": "SQLite", "details": "Stores scan records and user feedback"},
        ]
    }

@app.get("/api/model-metrics")
def get_model_metrics():
    metrics_path = BASE_DIR / "models" / "training_metrics.json"
    if not metrics_path.exists():
        raise HTTPException(status_code=503, detail="Training metrics are unavailable")
    report = json.loads(metrics_path.read_text(encoding="utf-8"))
    artifact = load_model()
    model = artifact["model"]
    importances = getattr(model, "feature_importances_", None)
    if importances is not None:
        report["feature_importances"] = [
            {"feature": name, "importance": float(value)}
            for name, value in sorted(
                zip(artifact["feature_names"], importances),
                key=lambda item: item[1], reverse=True
            )
        ]
    return report

@app.post("/api/scan")
def scan_url(request: ScanRequest):
    try:
        result = predict_url(request.url)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Prediction failed: {exc}")
    scan_id = str(uuid.uuid4())
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO scans (id, url, label, phishing_probability, legitimate_probability, features_json, shap_json, trusted_domain_match, model_phishing_probability) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (scan_id, result["url"], result["label"], result["phishing_probability"], result["legitimate_probability"], json.dumps(result["features"]), json.dumps(result["shap_explanation"]), int(result["trusted_domain_match"]), result["model_phishing_probability"]),
        )
    result["scan_id"] = scan_id
    return result

@app.get("/api/scans")
def list_scans(limit: int = 50):
    limit = max(1, min(limit, 200))
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """SELECT s.id, s.url, s.label, s.phishing_probability,
                      s.legitimate_probability, s.features_json, s.shap_json, s.trusted_domain_match,
                      s.model_phishing_probability, s.created_at,
                      (SELECT f.feedback FROM feedback f WHERE f.scan_id = s.id
                       ORDER BY f.created_at DESC, f.id DESC LIMIT 1) AS user_feedback
               FROM scans s ORDER BY s.created_at DESC LIMIT ?""",
            (limit,),
        ).fetchall()
    results = []
    for row in rows:
        item = {**dict(row), "features": json.loads(row["features_json"] or "{}"),
                "shap_explanation": json.loads(row["shap_json"]) if row["shap_json"] else None,
                "trusted_domain_match": bool(row["trusted_domain_match"])}
        try:
            _, hostname = canonicalize_url(item["url"])
            item["trusted_domain"] = get_trusted_domain_match(hostname)
            item["brand_impersonation_match"] = get_brand_impersonation_match(hostname) is not None
            item["impersonated_domain"] = get_brand_impersonation_match(hostname)
        except ValueError:
            item["trusted_domain"] = None
            item["brand_impersonation_match"] = False
            item["impersonated_domain"] = None
        results.append(item)
    return results

@app.delete("/api/scans/{scan_id}")
def delete_scan(scan_id: str):
    with sqlite3.connect(DB_PATH) as conn:
        exists = conn.execute("SELECT 1 FROM scans WHERE id = ?", (scan_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Scan not found")
        conn.execute("DELETE FROM feedback WHERE scan_id = ?", (scan_id,))
        conn.execute("DELETE FROM scans WHERE id = ?", (scan_id,))
    return {"status": "deleted", "scan_id": scan_id}

@app.delete("/api/scans")
def clear_scans():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("DELETE FROM feedback")
        conn.execute("DELETE FROM scans")
    return {"status": "cleared"}

@app.post("/api/feedback")
def submit_feedback(request: FeedbackRequest):
    if request.feedback not in {"correct", "false_positive", "false_negative"}:
        raise HTTPException(status_code=422, detail="Unsupported feedback value")
    with sqlite3.connect(DB_PATH) as conn:
        exists = conn.execute("SELECT 1 FROM scans WHERE id = ?", (request.scan_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Scan not found")
        conn.execute(
            "INSERT INTO feedback (scan_id, feedback, notes) VALUES (?, ?, ?)",
            (request.scan_id, request.feedback, request.notes),
        )
    return {"status": "received"}
