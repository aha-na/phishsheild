
"""PhishSheild FastAPI backend: real URL-only ML inference."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

try:
    from .predict import load_model, predict_url
    from .ml_model import (
        canonicalize_url,
        get_trusted_domain_match,
        get_brand_impersonation_match,
    )
except ImportError:
    from predict import load_model, predict_url
    from ml_model import (
        canonicalize_url,
        get_trusted_domain_match,
        get_brand_impersonation_match,
    )


BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "phishshield.db"


app = FastAPI(
    title="PhishSheild ML API",
    description="URL-only phishing detection using the trained PhishSheild Random Forest model.",
    version="3.0.0",
)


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
                label TEXT NOT NULL DEFAULT 'Unknown',
                phishing_probability REAL NOT NULL,
                legitimate_probability REAL NOT NULL,
                features_json TEXT NOT NULL,
                shap_json TEXT,
                trusted_domain_match INTEGER NOT NULL DEFAULT 0,
                model_phishing_probability REAL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Read existing columns
        columns = {
            row[1]
            for row in conn.execute("PRAGMA table_info(scans)").fetchall()
        }

        # Add missing columns to older databases
        migrations = {
            "label": "ALTER TABLE scans ADD COLUMN label TEXT NOT NULL DEFAULT 'Unknown'",
            "shap_json": "ALTER TABLE scans ADD COLUMN shap_json TEXT",
            "trusted_domain_match": (
                "ALTER TABLE scans ADD COLUMN trusted_domain_match "
                "INTEGER NOT NULL DEFAULT 0"
            ),
            "model_phishing_probability": (
                "ALTER TABLE scans ADD COLUMN model_phishing_probability REAL"
            ),
        }

        for column, sql in migrations.items():
            if column not in columns:
                conn.execute(sql)

        # Create feedback table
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
        return {
            "status": "healthy",
            "model_loaded": True,
            "model": artifact.get("champion", "unknown"),
        }
    except Exception as exc:
        return {
            "status": "degraded",
            "model_loaded": False,
            "error": str(exc),
        }


@app.get("/api/tech-stack")
def get_tech_stack():
    artifact = load_model()

    return {
        "layers": [
            {
                "layer": "Backend",
                "technology": "FastAPI",
                "details": "REST API for URL scanning",
            },
            {
                "layer": "Machine learning",
                "technology": artifact.get("champion", "Random Forest"),
                "details": "Trained URL-only classifier",
            },
            {
                "layer": "Database",
                "technology": "SQLite",
                "details": "Stores scan records and user feedback",
            },
        ]
    }


@app.get("/api/model-metrics")
def get_model_metrics():
    metrics_path = BASE_DIR / "models" / "training_metrics.json"

    if not metrics_path.exists():
        raise HTTPException(
            status_code=503,
            detail="Training metrics are unavailable",
        )

    report = json.loads(metrics_path.read_text(encoding="utf-8"))
    artifact = load_model()
    model = artifact["model"]

    importances = getattr(model, "feature_importances_", None)

    if importances is not None:
        report["feature_importances"] = [
            {
                "feature": name,
                "importance": float(value),
            }
            for name, value in sorted(
                zip(artifact["feature_names"], importances),
                key=lambda item: item[1],
                reverse=True,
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
        raise HTTPException(
            status_code=500,
            detail=f"Prediction failed: {exc}",
        )

    scan_id = str(uuid.uuid4())

    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO scans (
                id,
                url,
                label,
                phishing_probability,
                legitimate_probability,
                features_json,
                shap_json,
                trusted_domain_match,
                model_phishing_probability
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                scan_id,
                result["url"],
                result["label"],
                result["phishing_probability"],
                result["legitimate_probability"],
                json.dumps(result["features"]),
                json.dumps(result["shap_explanation"]),
                int(result["trusted_domain_match"]),
                result["model_phishing_probability"],
            ),
        )

    result["scan_id"] = scan_id
    return result



@app.get("/api/scans")
def list_scans(limit: int = 50):
    limit = max(1, min(limit, 200))

    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row

        # Detect the actual columns in the database
        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(scans)").fetchall()
        }

        if not columns:
            raise HTTPException(
                status_code=500,
                detail="Scans table does not exist in the configured database."
            )

        # Build a SELECT that works with older database schemas
        optional_columns = {
            "label": "'Unknown' AS label",
            "shap_json": "NULL AS shap_json",
            "trusted_domain_match": "0 AS trusted_domain_match",
            "model_phishing_probability": "NULL AS model_phishing_probability",
        }

        selected_columns = [
            "id",
            "url",
            "phishing_probability",
            "legitimate_probability",
            "features_json",
            "created_at",
        ]

        for column, fallback in optional_columns.items():
            if column in columns:
                selected_columns.append(column)
            else:
                selected_columns.append(fallback)

        query = f"""
            SELECT {", ".join(selected_columns)}
            FROM scans
            ORDER BY created_at DESC
            LIMIT ?
        """

        rows = conn.execute(query, (limit,)).fetchall()

        # Check whether feedback table exists
        feedback_exists = conn.execute("""
            SELECT name FROM sqlite_master
            WHERE type='table' AND name='feedback'
        """).fetchone() is not None

        results = []

        for row in rows:
            item = dict(row)

            item["features"] = json.loads(
                item.pop("features_json") or "{}"
            )

            item["shap_explanation"] = (
                json.loads(item["shap_json"])
                if item.get("shap_json")
                else None
            )

            item["trusted_domain_match"] = bool(
                item["trusted_domain_match"]
            )

            item["user_feedback"] = None

            if feedback_exists:
                feedback = conn.execute(
                    """
                    SELECT feedback FROM feedback
                    WHERE scan_id = ?
                    ORDER BY created_at DESC, id DESC
                    LIMIT 1
                    """,
                    (item["id"],),
                ).fetchone()

                if feedback:
                    item["user_feedback"] = feedback["feedback"]

            try:
                _, hostname = canonicalize_url(item["url"])

                item["trusted_domain"] = get_trusted_domain_match(hostname)

                brand_match = get_brand_impersonation_match(hostname)

                item["brand_impersonation_match"] = brand_match is not None
                item["impersonated_domain"] = brand_match

            except ValueError:
                item["trusted_domain"] = None
                item["brand_impersonation_match"] = False
                item["impersonated_domain"] = None

            results.append(item)

    return results

@app.delete("/api/scans")
def clear_scans():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("DELETE FROM feedback")
        conn.execute("DELETE FROM scans")

    return {"status": "cleared"}


@app.post("/api/feedback")
def submit_feedback(request: FeedbackRequest):

    if request.feedback not in {
        "correct",
        "false_positive",
        "false_negative",
    }:
        raise HTTPException(
            status_code=422,
            detail="Unsupported feedback value",
        )

    with sqlite3.connect(DB_PATH) as conn:

        exists = conn.execute(
            "SELECT 1 FROM scans WHERE id = ?",
            (request.scan_id,),
        ).fetchone()

        if not exists:
            raise HTTPException(
                status_code=404,
                detail="Scan not found",
            )

        conn.execute(
            """
            INSERT INTO feedback (scan_id, feedback, notes)
            VALUES (?, ?, ?)
            """,
            (
                request.scan_id,
                request.feedback,
                request.notes,
            ),
        )

    return {"status": "received"}

@app.get("/api/debug/database")
def debug_database():
    with sqlite3.connect(DB_PATH) as conn:
        return {
            "database_path": str(DB_PATH),
            "tables": [
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            ],
            "scans_columns": [
                row[1]
                for row in conn.execute(
                    "PRAGMA table_info(scans)"
                ).fetchall()
            ],
        }
