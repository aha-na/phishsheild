
"""PhishSheild FastAPI backend: URL-only ML inference with legacy SQLite support."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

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
    version="3.1.0",
)


# ---------------------------------------------------------
# CORS CONFIGURATION
# ---------------------------------------------------------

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
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type"],
)


# ---------------------------------------------------------
# REQUEST MODELS
# ---------------------------------------------------------

class ScanRequest(BaseModel):
    url: str = Field(min_length=3, max_length=4096)


class FeedbackRequest(BaseModel):
    scan_id: str
    feedback: str
    notes: Optional[str] = None


# ---------------------------------------------------------
# DATABASE HELPERS
# ---------------------------------------------------------

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def get_scan_columns(conn):
    return {
        row["name"]: row
        for row in conn.execute("PRAGMA table_info(scans)").fetchall()
    }


def init_db() -> None:
    """Create tables and migrate old databases without deleting records."""

    with get_db_connection() as conn:

        # Create the current schema if this is a new database.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS scans (
                id TEXT PRIMARY KEY,
                url TEXT NOT NULL,
                label TEXT NOT NULL DEFAULT 'Unknown',
                phishing_probability REAL NOT NULL DEFAULT 0,
                legitimate_probability REAL NOT NULL DEFAULT 0,
                features_json TEXT NOT NULL DEFAULT '{}',
                shap_json TEXT,
                trusted_domain_match INTEGER NOT NULL DEFAULT 0,
                model_phishing_probability REAL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        columns = get_scan_columns(conn)

        # Add columns required by the current API.
        migrations = {
            "label": """
                ALTER TABLE scans
                ADD COLUMN label TEXT NOT NULL DEFAULT 'Unknown'
            """,
            "phishing_probability": """
                ALTER TABLE scans
                ADD COLUMN phishing_probability REAL NOT NULL DEFAULT 0
            """,
            "legitimate_probability": """
                ALTER TABLE scans
                ADD COLUMN legitimate_probability REAL NOT NULL DEFAULT 0
            """,
            "features_json": """
                ALTER TABLE scans
                ADD COLUMN features_json TEXT NOT NULL DEFAULT '{}'
            """,
            "shap_json": """
                ALTER TABLE scans
                ADD COLUMN shap_json TEXT
            """,
            "trusted_domain_match": """
                ALTER TABLE scans
                ADD COLUMN trusted_domain_match INTEGER NOT NULL DEFAULT 0
            """,
            "model_phishing_probability": """
                ALTER TABLE scans
                ADD COLUMN model_phishing_probability REAL
            """,
            "created_at": """
                ALTER TABLE scans
                ADD COLUMN created_at TEXT DEFAULT CURRENT_TIMESTAMP
            """,
        }

        for column, sql in migrations.items():
            if column not in columns:
                conn.execute(sql)

        # Create feedback table if it does not already exist.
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

        conn.commit()


@app.on_event("startup")
def startup_event():
    init_db()


# ---------------------------------------------------------
# GENERAL HELPERS
# ---------------------------------------------------------

def safe_json(value, fallback=None):
    if fallback is None:
        fallback = {}

    if value is None:
        return fallback

    if isinstance(value, (dict, list)):
        return value

    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return fallback


def get_hostname(url: str) -> str:
    try:
        _, hostname = canonicalize_url(url)
        return hostname
    except Exception:
        return urlparse(url).hostname or ""


def get_probability(result, key, fallback=0.0):
    try:
        return float(result.get(key, fallback))
    except (TypeError, ValueError):
        return fallback


def build_legacy_advice(result):
    label = result.get("label", "Unknown")

    if label.lower() in {"phishing", "malicious", "high risk"}:
        return (
            "This URL has been classified as potentially malicious. "
            "Avoid entering personal information or credentials."
        )

    return (
        "This URL has been assessed by the phishing detection model. "
        "Always verify the website before entering sensitive information."
    )


# ---------------------------------------------------------
# DATABASE INSERTION
# ---------------------------------------------------------

def save_scan(scan_id: str, result: dict) -> None:
    """
    Save a scan using whichever columns exist in the database.

    This supports both the original PhishSheild schema and
    the newer API schema.
    """

    url = result["url"]
    label = result.get("label", "Unknown")

    phishing_probability = get_probability(
        result, "phishing_probability"
    )

    legitimate_probability = get_probability(
        result,
        "legitimate_probability",
        1.0 - phishing_probability,
    )

    features = result.get("features", {})
    shap_explanation = result.get("shap_explanation")

    hostname = get_hostname(url)

    # Legacy database values.
    predicted_class = label
    risk_score = round(phishing_probability * 100)
    confidence = round(
        max(phishing_probability, legitimate_probability) * 100
    )

    actionable_steps = result.get("actionable_steps", [])

    if not actionable_steps:
        actionable_steps = (
            ["Avoid entering credentials or payment details."]
            if phishing_probability >= 0.5
            else ["Verify the website address before sharing information."]
        )

    values = {
        "id": scan_id,
        "url": url,
        "domain": hostname,
        "label": label,
        "predicted_class": predicted_class,
        "risk_score": risk_score,
        "confidence": confidence,
        "phishing_probability": phishing_probability,
        "legitimate_probability": legitimate_probability,
        "features_json": json.dumps(features),
        "shap_json": json.dumps(shap_explanation),
        "shap_factors_json": json.dumps(shap_explanation or []),
        "plain_language_advice": result.get(
            "plain_language_advice",
            build_legacy_advice(result),
        ),
        "actionable_steps_json": json.dumps(actionable_steps),
        "trusted_domain_match": int(
            bool(result.get("trusted_domain_match", False))
        ),
        "model_phishing_probability": get_probability(
            result,
            "model_phishing_probability",
            phishing_probability,
        ),
        "user_feedback": None,
    }

    with get_db_connection() as conn:

        columns = get_scan_columns(conn)

        # Include only columns that actually exist.
        insert_values = {
            key: value
            for key, value in values.items()
            if key in columns
        }

        # Add timestamp only if the table has that column.
        if "created_at" in columns:
            insert_values["created_at"] = None

        # Ensure all required legacy columns receive values.
        for column, info in columns.items():

            not_null = bool(info["notnull"])
            has_default = info["dflt_value"] is not None
            is_primary_key = bool(info["pk"])

            if (
                not_null
                and not has_default
                and not is_primary_key
                and column not in insert_values
            ):
                raise RuntimeError(
                    f"Database column '{column}' is required "
                    "but has no value mapping in save_scan()."
                )

        column_names = list(insert_values.keys())

        placeholders = ", ".join("?" for _ in column_names)

        sql = f"""
            INSERT INTO scans ({", ".join(column_names)})
            VALUES ({placeholders})
        """

        conn.execute(
            sql,
            [insert_values[column] for column in column_names],
        )

        conn.commit()


# ---------------------------------------------------------
# HEALTH CHECK
# ---------------------------------------------------------

@app.get("/api/health")
def health_check():
    try:
        artifact = load_model()

        return {
            "status": "healthy",
            "model_loaded": True,
            "model": artifact.get("champion", "Random Forest"),
        }

    except Exception as exc:
        return {
            "status": "degraded",
            "model_loaded": False,
            "error": str(exc),
        }


# ---------------------------------------------------------
# TECH STACK
# ---------------------------------------------------------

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
                "technology": artifact.get(
                    "champion", "Random Forest"
                ),
                "details": "Trained URL-only classifier",
            },
            {
                "layer": "Database",
                "technology": "SQLite",
                "details": "Stores scan records and user feedback",
            },
        ]
    }


# ---------------------------------------------------------
# MODEL METRICS
# ---------------------------------------------------------

@app.get("/api/model-metrics")
def get_model_metrics():

    metrics_path = BASE_DIR / "models" / "training_metrics.json"

    if not metrics_path.exists():
        raise HTTPException(
            status_code=503,
            detail="Training metrics are unavailable",
        )

    report = json.loads(
        metrics_path.read_text(encoding="utf-8")
    )

    artifact = load_model()
    model = artifact["model"]

    importances = getattr(
        model, "feature_importances_", None
    )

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


# ---------------------------------------------------------
# URL SCANNING
# ---------------------------------------------------------

@app.post("/api/scan")
def scan_url(request: ScanRequest):

    try:
        result = predict_url(request.url)

    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        )

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Prediction failed: {exc}",
        )

    scan_id = str(uuid.uuid4())

    try:
        save_scan(scan_id, result)

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Could not save scan to database: {exc}",
        )

    result["scan_id"] = scan_id

    return result


# ---------------------------------------------------------
# SCAN HISTORY
# ---------------------------------------------------------

@app.get("/api/scans")
def list_scans(limit: int = 50):

    limit = max(1, min(limit, 200))

    results = []

    with get_db_connection() as conn:

        columns = get_scan_columns(conn)

        if not columns:
            raise HTTPException(
                status_code=500,
                detail="Scans table does not exist.",
            )

        # Select existing columns, using safe fallbacks
        # for columns that are not present.
        def select_column(name, fallback):
            if name in columns:
                return f'"{name}" AS "{name}"'
            return f'{fallback} AS "{name}"'

        query = f"""
            SELECT
                {select_column("id", "NULL")},
                {select_column("url", "''")},
                {select_column("label", "'Unknown'")},
                {select_column("phishing_probability", "0")},
                {select_column("legitimate_probability", "0")},
                {select_column("features_json", "'{}'")},
                {select_column("shap_json", "NULL")},
                {select_column("trusted_domain_match", "0")},
                {select_column("model_phishing_probability", "NULL")},
                {select_column("created_at", "NULL")},
                {select_column("predicted_class", "'Unknown'")},
                {select_column("risk_score", "0")},
                {select_column("confidence", "0")},
                {select_column("shap_factors_json", "NULL")},
                {select_column("user_feedback", "NULL")}
            FROM scans
            ORDER BY created_at DESC
            LIMIT ?
        """

        rows = conn.execute(query, (limit,)).fetchall()

        feedback_exists = conn.execute("""
            SELECT 1
            FROM sqlite_master
            WHERE type = 'table'
            AND name = 'feedback'
        """).fetchone() is not None

        for row in rows:

            item = dict(row)

            # Prefer new label, otherwise use old predicted_class.
            if (
                not item["label"]
                or item["label"] == "Unknown"
            ):
                item["label"] = item["predicted_class"]

            # Older records may only have risk_score.
            if not item["phishing_probability"]:
                item["phishing_probability"] = (
                    float(item["risk_score"] or 0) / 100
                )

            if not item["legitimate_probability"]:
                item["legitimate_probability"] = (
                    1.0 - float(item["phishing_probability"])
                )

            item["features"] = safe_json(
                item.pop("features_json"),
                {},
            )

            shap_data = (
                item.get("shap_json")
                or item.get("shap_factors_json")
            )

            item["shap_explanation"] = safe_json(
                shap_data,
                None,
            )

            item["trusted_domain_match"] = bool(
                item["trusted_domain_match"]
            )

            item["user_feedback"] = (
                item.get("user_feedback") or None
            )

            # Use the feedback table if it contains a newer response.
            if feedback_exists:
                feedback = conn.execute(
                    """
                    SELECT feedback
                    FROM feedback
                    WHERE scan_id = ?
                    ORDER BY created_at DESC, id DESC
                    LIMIT 1
                    """,
                    (item["id"],),
                ).fetchone()

                if feedback:
                    item["user_feedback"] = feedback["feedback"]

            # Preserve legacy fields for older frontend components.
            item["predicted_class"] = item["label"]

            try:
                _, hostname = canonicalize_url(item["url"])

                item["trusted_domain"] = (
                    get_trusted_domain_match(hostname)
                )

                brand_match = get_brand_impersonation_match(
                    hostname
                )

                item["brand_impersonation_match"] = (
                    brand_match is not None
                )

                item["impersonated_domain"] = brand_match

            except Exception:
                item["trusted_domain"] = None
                item["brand_impersonation_match"] = False
                item["impersonated_domain"] = None

            results.append(item)

    return results


# ---------------------------------------------------------
# DELETE ONE SCAN
# ---------------------------------------------------------

@app.delete("/api/scans/{scan_id}")
def delete_scan(scan_id: str):

    with get_db_connection() as conn:

        exists = conn.execute(
            "SELECT 1 FROM scans WHERE id = ?",
            (scan_id,),
        ).fetchone()

        if not exists:
            raise HTTPException(
                status_code=404,
                detail="Scan not found",
            )

        conn.execute(
            "DELETE FROM feedback WHERE scan_id = ?",
            (scan_id,),
        )

        conn.execute(
            "DELETE FROM scans WHERE id = ?",
            (scan_id,),
        )

        conn.commit()

    return {
        "status": "deleted",
        "scan_id": scan_id,
    }


# ---------------------------------------------------------
# CLEAR SCAN HISTORY
# ---------------------------------------------------------

@app.delete("/api/scans")
def clear_scans():

    with get_db_connection() as conn:

        conn.execute("DELETE FROM feedback")
        conn.execute("DELETE FROM scans")

        conn.commit()

    return {"status": "cleared"}


# ---------------------------------------------------------
# USER FEEDBACK
# ---------------------------------------------------------

@app.post("/api/feedback")
def submit_feedback(request: FeedbackRequest):

    allowed_feedback = {
        "correct",
        "false_positive",
        "false_negative",
    }

    if request.feedback not in allowed_feedback:
        raise HTTPException(
            status_code=422,
            detail="Unsupported feedback value",
        )

    with get_db_connection() as conn:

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

        conn.commit()

    return {"status": "received"}


# ---------------------------------------------------------
# DATABASE DIAGNOSTICS
# ---------------------------------------------------------

@app.get("/api/debug/database")
def debug_database():

    with get_db_connection() as conn:

        tables = [
            row["name"]
            for row in conn.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                """
            ).fetchall()
        ]

        columns = [
            dict(row)
            for row in conn.execute(
                "PRAGMA table_info(scans)"
            ).fetchall()
        ]

        scan_count = conn.execute(
            "SELECT COUNT(*) FROM scans"
        ).fetchone()[0]

        return {
            "database_path": str(DB_PATH),
            "tables": tables,
            "scans_columns": columns,
            "scan_count": scan_count,
        }
