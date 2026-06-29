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
# Confidence calculator & label assignment
# ---------------------------------------------------------------------------

def compute_confidence(llm_score: float, stylo_score: float, short_text: bool = False) -> float:
    """
    Combine LLM and stylometric scores into a final confidence score.

    For normal-length text: weighted average (60% LLM, 40% stylometric).
    For short text (< 5 sentences or < 60 words): stylometrics are unreliable
    due to small sample size, so the LLM score is used directly. This matches
    the short-text edge case documented in planning.md.
    """
    if short_text:
        return round(llm_score, 4)
    return round(0.6 * llm_score + 0.4 * stylo_score, 4)


def assign_label(confidence: float) -> tuple[str, str, str]:
    """
    Map a confidence score to a classification, short label, and full
    transparency label text shown to readers on the platform.

    Returns (classification, short_label, label_text).

    Thresholds (from planning.md):
        0.00 - 0.39  -> High confidence human
        0.40 - 0.69  -> Uncertain
        0.70 - 1.00  -> High confidence AI

    False-positive protection: the "High confidence AI" verdict is
    intentionally reserved for scores >= 0.70 so borderline cases
    always fall into "Uncertain" rather than wrongly flagging human work.
    """
    if confidence < 0.40:
        return (
            "likely_human",
            "High confidence human",
            (
                "High confidence human. "
                "Analysis found strong evidence that a human author wrote this content. "
                "This assessment is based on multiple detection signals and is not a "
                "definitive determination."
            ),
        )
    elif confidence < 0.70:
        return (
            "uncertain",
            "Uncertain",
            (
                "Uncertain. "
                "Analysis could not confidently determine whether this content is "
                "human or AI-generated. The available evidence is mixed or inconclusive."
            ),
        )
    else:
        return (
            "likely_ai",
            "High confidence AI",
            (
                "High confidence AI. "
                "Analysis found strong evidence that this content was generated or "
                "substantially assisted by AI. This assessment is based on multiple "
                "detection signals and is not a definitive determination."
            ),
        )


def stylometric_analyze(text: str) -> float:
    """
    Signal 2: Stylometric heuristics.

    Computes three structural metrics and combines them into a single
    AI-likelihood score in [0.0, 1.0]:

      1. Sentence length variance (SLV)
         AI text tends to have uniform sentence lengths; human writing
         is more variable. Low variance → higher AI likelihood.

      2. Type-token ratio (TTR)
         Vocabulary diversity: unique words / total words.
         AI text tends toward slightly lower diversity at the local level.
         Lower TTR → higher AI likelihood.

      3. Punctuation density (PD)
         Punctuation characters / total characters.
         AI text is often punctuated more consistently and densely than
         casual human writing. Higher density → higher AI likelihood.

    Each metric is normalised to [0.0, 1.0] and averaged into a combined
    stylometric score. Short texts (< 2 sentences or < 20 words) return
    0.5 to signal genuine uncertainty rather than a false reading.
    """
    import re
    import math

    text = text.strip()
    if not text:
        return 0.5

    # ── Tokenise ─────────────────────────────────────────────────────────────
    sentences = [s.strip() for s in re.split(r'(?<=[.!?])\s+', text) if s.strip()]
    words     = re.findall(r"\b\w+\b", text.lower())

    if len(sentences) < 2 or len(words) < 20:
        return 0.5, True   # not enough signal; flag as short text

    # Flag short texts (under 5 sentences or 60 words) so compute_confidence
    # can defer entirely to the LLM score rather than dilute it with unreliable
    # stylometric readings caused by small sample size.
    is_short = len(sentences) < 5 or len(words) < 60

    # ── Metric 1: Sentence length variance ───────────────────────────────────
    # Low variance (uniform lengths) → AI-like → higher score.
    sent_lengths = [len(re.findall(r"\b\w+\b", s)) for s in sentences]
    mean_len     = sum(sent_lengths) / len(sent_lengths)
    variance     = sum((l - mean_len) ** 2 for l in sent_lengths) / len(sent_lengths)
    std_dev      = math.sqrt(variance)

    # Human writing std_dev is typically 4-12 words; AI text is closer to 0-4.
    # Tightened normaliser: /10 instead of /15 so moderate uniformity registers more strongly.
    slv_score = 1.0 - min(std_dev / 10.0, 1.0)

    # ── Metric 2: Type-token ratio ────────────────────────────────────────────
    # Lower vocabulary diversity → more AI-like → higher score.
    ttr = len(set(words)) / len(words)

    # Map TTR range [0.6, 0.95] → AI score [1.0, 0.0]; clamp outside that range.
    # Shifted up from [0.4, 0.9]: short formal text naturally has high TTR,
    # so the upper bound must reach 0.95 to avoid always scoring near zero.
    ttr_score = 1.0 - max(0.0, min((ttr - 0.6) / 0.35, 1.0))

    # ── Metric 3: Punctuation density ────────────────────────────────────────
    # Higher punctuation density → more AI-like → higher score.
    punct_chars = sum(1 for ch in text if ch in '.,;:!?"\'-–—()')
    pd          = punct_chars / max(len(text), 1)

    # Map PD range [0.005, 0.08] → AI score [0.0, 1.0]; clamp outside that range.
    # Lowered floor from 0.02 to 0.005 so lightly punctuated AI text isn't zeroed out.
    pd_score = max(0.0, min((pd - 0.005) / 0.075, 1.0))

    # ── Combine metrics ───────────────────────────────────────────────────────
    # TTR is down-weighted: short texts always have high TTR regardless of authorship.
    stylo_score = round((0.45 * slv_score) + (0.15 * ttr_score) + (0.40 * pd_score), 4)
    return stylo_score, is_short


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

    # --- Signal 2: Stylometric heuristics ---
    stylo_score, is_short = stylometric_analyze(text)

    # --- Combine signals ---
    # Short texts defer entirely to the LLM score (see compute_confidence).
    confidence = compute_confidence(llm_score, stylo_score, short_text=is_short)
    attribution, label, label_text = assign_label(confidence)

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
            (text, creator_id, attribution, confidence, label_text,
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
        "label_text":  label_text,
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
# POST /appeal
# ---------------------------------------------------------------------------

@app.route("/appeal", methods=["POST"])
@limiter.limit("10 per minute;100 per day")
def appeal():
    """
    Accept a creator's appeal against their content's classification.

    Request body (JSON):
        {
            "content_id":        <int>,
            "creator":           "<name or identifier of the appellant>",
            "reason":            "<explanation of why the classification is incorrect>"
        }

    On success the content's status moves from "classified" to "under_review"
    and a structured audit log entry is created. The original classification
    is preserved until a human reviewer makes a final decision.

    Response (JSON):
        { "status": "under_review" }
    """
    body = request.get_json(silent=True)
    if not body:
        return jsonify({"error": "Request body must be JSON."}), 400

    content_id = body.get("content_id")
    creator    = body.get("creator", "").strip()
    reason     = body.get("reason", "").strip()

    if content_id is None:
        return jsonify({"error": "'content_id' is required."}), 400
    if not creator:
        return jsonify({"error": "'creator' is required."}), 400
    if not reason:
        return jsonify({"error": "'reason' is required."}), 400

    timestamp = now_iso()

    with get_db() as conn:
        # Verify the content record exists and is in a appealable state
        row = conn.execute(
            "SELECT id, classification, confidence, status FROM content WHERE id = ?",
            (content_id,),
        ).fetchone()

        if row is None:
            return jsonify({"error": f"No content found with id {content_id}."}), 404

        if row["status"] == "under_review":
            return jsonify({"error": "An appeal for this content is already under review."}), 409

        # Update content status to under_review
        conn.execute(
            "UPDATE content SET status = 'under_review' WHERE id = ?",
            (content_id,),
        )

        # Write structured audit log entry for the appeal
        conn.execute(
            """
            INSERT INTO audit_log
                (content_id, creator_id, event, attribution, confidence,
                 appeal_reason, timestamp, status)
            VALUES (?, ?, 'appeal_received', ?, ?, ?, ?, 'under_review')
            """,
            (
                content_id,
                creator,
                row["classification"],
                row["confidence"],
                reason,
                timestamp,
            ),
        )

    return jsonify({"status": "under_review"}), 200


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    init_db()
    app.run(debug=True)