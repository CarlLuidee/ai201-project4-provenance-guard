import os
import json
import time
import sqlite3
from datetime import datetime, timezone
from dotenv import load_dotenv
from flask import Flask, request, jsonify
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from groq import Groq

load_dotenv()

app = Flask(__name__)

# ---------------------------------------------------------------------------
# Rate limiting
# ---------------------------------------------------------------------------
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],          # limits applied per-route, not globally
    storage_uri="memory://",
)

# ---------------------------------------------------------------------------
# Database setup
# ---------------------------------------------------------------------------
DB_PATH = "provenance_guard.db"


def get_db():
    """Return a connection to the SQLite audit database."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Create tables if they do not already exist."""
    with get_db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS content (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                text            TEXT    NOT NULL,
                creator_id      TEXT    NOT NULL,
                classification  TEXT    NOT NULL,
                confidence      REAL    NOT NULL,
                label           TEXT    NOT NULL,
                llm_score       REAL,
                stylo_score     REAL,
                status          TEXT    NOT NULL DEFAULT 'classified',
                created_at      TEXT    NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audit_log (
                id                      INTEGER PRIMARY KEY AUTOINCREMENT,
                content_id              INTEGER NOT NULL,
                creator_id              TEXT,
                event                   TEXT    NOT NULL,
                attribution             TEXT,
                confidence              REAL,
                llm_score               REAL,
                stylo_score             REAL,
                appeal_reason           TEXT,
                timestamp               TEXT    NOT NULL,
                status                  TEXT    NOT NULL,
                FOREIGN KEY (content_id) REFERENCES content(id)
            );
        """)


def now_iso() -> str:
    """Return the current UTC time as an ISO-8601 string."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


# ---------------------------------------------------------------------------
# Signal 1: LLM-based classification (Groq)
# ---------------------------------------------------------------------------
GROQ_MODEL = "llama-3.3-70b-versatile"

GROQ_SYSTEM_PROMPT = """You are an expert forensic linguist specialising in AI-generated text detection.

Analyse the supplied text and estimate the probability that it was generated (wholly or substantially) by an AI language model rather than written by a human.

Respond with a single JSON object — no markdown fences, no extra keys — in exactly this format:
{
  "score": <float between 0.0 and 1.0>,
  "reason": "<one or two sentences explaining the key signals>"
}

Score guide:
  0.0  → near-certain human authorship
  0.5  → genuinely ambiguous
  1.0  → near-certain AI authorship

Important considerations:
- Formal, structured, or polished human writing should NOT automatically score high.
- Highly edited AI text may score lower; that is expected.
- Short texts (1-3 sentences) are inherently uncertain; reflect that in the score.
"""


def llm_classify(text: str) -> dict:
    """
    Call the Groq API to get an AI-likelihood score for *text*.

    Returns a dict with keys:
        score  (float) – AI likelihood in [0.0, 1.0]
        reason (str)   – brief explanation from the model

    Raises RuntimeError on API or parse errors.
    """
    client = Groq(api_key=os.environ["GROQ_API_KEY"])

    response = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[
            {"role": "system", "content": GROQ_SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ],
        temperature=0.0,    # deterministic scoring
        max_tokens=256,
    )

    raw = response.choices[0].message.content.strip()

    try:
        result = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Groq returned non-JSON content: {raw!r}") from exc

    score = result.get("score")
    if score is None or not (0.0 <= float(score) <= 1.0):
        raise RuntimeError(f"Groq returned an invalid score: {score!r}")

    return {"score": float(score), "reason": result.get("reason", "")}


# ---------------------------------------------------------------------------
# Confidence calculator & label assignment  (stubs — completed in M4 / M5)
# ---------------------------------------------------------------------------

def compute_confidence(llm_score: float, stylo_score: float) -> float:
    """Weighted average: 60 % LLM + 40 % stylometric."""
    return round(0.6 * llm_score + 0.4 * stylo_score, 4)


def assign_label(confidence: float) -> tuple[str, str]:
    """
    Return (classification, label) based on the confidence score.

    Thresholds (from planning.md):
        0.00 – 0.39  → High confidence human
        0.40 – 0.69  → Uncertain
        0.70 – 1.00  → High confidence AI
    """
    if confidence < 0.40:
        return "likely_human", "High confidence human"
    elif confidence < 0.70:
        return "uncertain", "Uncertain"
    else:
        return "likely_ai", "High confidence AI"


def stylometric_analyze(text: str) -> float:
    """
    Placeholder — implemented fully in M4.
    Returns 0.5 (neutral) so the full pipeline runs end-to-end in M3.
    """
    return 0.5


# ---------------------------------------------------------------------------
# POST /submit
# ---------------------------------------------------------------------------

@app.route("/submit", methods=["POST"])
@limiter.limit("10 per minute;100 per day")
def submit():
    """
    Analyse submitted text and return an attribution result.

    Request body (JSON):
        {
            "text":       "<text to analyse>",
            "creator_id": "<submitter identifier>"
        }

    Response (JSON):
        {
            "content_id":     <int>,
            "attribution":    <str>,
            "confidence":     <float>,
            "label":          <str>,
            "status":         "classified"
        }
    """
    body = request.get_json(silent=True)
    if not body:
        return jsonify({"error": "Request body must be JSON."}), 400

    text = body.get("text", "")
    creator_id = body.get("creator_id", "")

    if not isinstance(text, str) or not text.strip():
        return jsonify({"error": "'text' must be a non-empty string."}), 400
    if not isinstance(creator_id, str) or not creator_id.strip():
        return jsonify({"error": "'creator_id' must be a non-empty string."}), 400

    # --- Signal 1: LLM classification ---
    try:
        llm_result = llm_classify(text)
        llm_score = llm_result["score"]
    except RuntimeError as exc:
        app.logger.error("LLM classification failed: %s", exc)
        return jsonify({"error": "LLM classification service unavailable."}), 502

    # --- Signal 2: Stylometric heuristics (stub — implemented in M4) ---
    stylo_score = stylometric_analyze(text)

    # --- Combine signals ---
    confidence = compute_confidence(llm_score, stylo_score)
    attribution, label = assign_label(confidence)

    # --- Persist to database ---
    timestamp = now_iso()
    with get_db() as conn:
        cursor = conn.execute(
            """
            INSERT INTO content
                (text, creator_id, classification, confidence, label,
                 llm_score, stylo_score, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'classified', ?)
            """,
            (text, creator_id, attribution, confidence, label,
             llm_score, stylo_score, timestamp),
        )
        content_id = cursor.lastrowid

        conn.execute(
            """
            INSERT INTO audit_log
                (content_id, creator_id, event, attribution, confidence,
                 llm_score, stylo_score, timestamp, status)
            VALUES (?, ?, 'classified', ?, ?, ?, ?, ?, 'classified')
            """,
            (content_id, creator_id, attribution, confidence,
             llm_score, stylo_score, timestamp),
        )

    return jsonify({
        "content_id":  content_id,
        "attribution": attribution,
        "confidence":  confidence,
        "label":       label,
        "status":      "classified",
    }), 200


# ---------------------------------------------------------------------------
# GET /log
# ---------------------------------------------------------------------------

@app.route("/log", methods=["GET"])
def get_log():
    """
    Return the 20 most recent audit log entries as JSON.

    Response (JSON):
        { "entries": [ { ...log fields... }, ... ] }
    """
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT
                content_id,
                creator_id,
                event,
                attribution,
                confidence,
                llm_score,
                stylo_score,
                appeal_reason,
                timestamp,
                status
            FROM audit_log
            ORDER BY id DESC
            LIMIT 20
            """
        ).fetchall()

    entries = [dict(row) for row in rows]
    return jsonify({"entries": entries}), 200


# ---------------------------------------------------------------------------
# POST /appeal  (stub — implemented fully in M5)
# ---------------------------------------------------------------------------

@app.route("/appeal", methods=["POST"])
@limiter.limit("10 per minute;100 per day")
def appeal():
    """Stub endpoint — full implementation in M5."""
    return jsonify({"status": "not_implemented"}), 501


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    init_db()
    app.run(debug=True)