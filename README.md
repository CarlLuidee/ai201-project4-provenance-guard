# ai201-project4-provenance-guard

---

## Detection signals

1. LLM-based classification (Groq): the model's assessment of whether the text reads as human or AI-generated. Captures semantic and stylistic coherence holistically. LLM-based classification may be influenced by writing style rather than actual provenance.

2. Stylometric heuristics: measurable statistical properties that differ between human and AI writing, such as sentence length variance, type-token ratio (vocabulary diversity), punctuation density, or average sentence complexity. AI text tends to be more uniform; human writing is more variable. Computable in pure Python. Stylometric heuristics can misclassify texts that naturally exhibit low vocabulary diversity or consistent sentence structure.

Neither signal can independently reliably determine the authorship of a written work. Human writing tends to vary widely, and some human-made written works may exhibit qualities similar or identical to those of AI-generated text or vice versa. Skilled human writers may produce polished, uniform prose that resembles AI-generated text, and AI-generated text can be edited to appear more human or deviate from common patterns that identify it as AI-generated. Thus, each signal helps cover the other's weaknesses.

Both signals output a score measuring the likelihood that the provided text is AI-generated, ranging from 0.0 (least likely) to 1.0 (most likely). Then, the weighted average of the outputs from both signals will be computed to obtain the final confidence score.

The Groq model will return a JSON. For example:

{
 "score": 0.82,
 "reason": "Writing exhibits highly uniform sentence structure..."
}

Only the numeric score is used in confidence calculations.

---

## Uncertainty representation

The confidence score represents how confident the system is that the provided text is AI-generated. The score is based on the combined outputs of all detection signals. High certainty means that both signals agree that a human or an AI made it, and uncertainty occurs when they disagree. 

0.0 = strong evidence that a human wrote it

0.6 = uncertain evidence, signals do not agree with each other

1.0 = strong evidence that it is AI-generated

Each signal will generate an AI likelihood score from 0.0 to 1.0. The weighted average will be computed using the formula: final score = (0.6 * LLM score) + (0.4 * stylometric score)

The LLM score has a greater influence on the final score because LLM-based classification evaluates using semantic and stylistic patterns that simple statistical features cannot capture. At the same time, stylometric heuristics provide an independent structural signal that helps balance the LLM's judgment.

| Score threshold | Label |
|-----------------|-------|
| 0.00 - 0.39 | High confidence human |
| 0.40 - 0.69 | Uncertain |
| 0.70 - 1.00 | High confidence AI |

**Example 1:**

attribution : likely_ai
confidence  : 0.7
content_id  : 20
label       : High confidence AI
label_text  : High confidence AI. Analysis found strong evidence that this content was generated or substantially assisted by AI. This assessment is based on multiple detection signals and is not a definitive determination.
status      : classified

**Example 2:**

attribution : likely_human
confidence  : 0.2
content_id  : 21
label       : High confidence human
label_text  : High confidence human. Analysis found strong evidence that a human author wrote this content. This assessment is based on multiple detection signals and is not a definitive determination.
status      : classified

---

## Transparency label design

**AI-generated conclusion**

Label: High confidence AI

Analysis found strong evidence that the content was generated or substantially assisted by AI. This assessment is based on multiple detection signals and is not a definitive determination.

**Human conclusion**

Label: High confidence human

Analysis found strong evidence that a human author wrote the content. This assessment is based on multiple detection signals and is not a definitive determination.

**Uncertain conclusion**

Label: Uncertain

Analysis could not confidently determine whether the content is human or AI-generated. The available evidence is mixed or inconclusive.

---

## Appeals workflow

**Who can submit an appeal**

Only the creator of the original content can submit an appeal for their work's evaluation result.

**Required information**

1. A form of identification (e.g., name, title, ID, etc.) of the work
2. Name of creator or author
3. A short explanation of why the appellant believes the classification is incorrect 

A timestamp at the time of the appeal's submission is included with the provided information.

**When an appeal is received**

The system stores the appeal, updates the content's status from "classified" to "under review", then creates a structured audit log entry containing:

- content ID
- original classification
- original confidence score
- detection signals used
- appeal reason
- timestamp
- updated

The original classification is kept until a human reviewer makes a final decision.

**What human reviewers see**

- Content ID
- Submitted content
- Original attribution result
- Confidence score
- Individual signal outputs
- Final transparency label shown to readers
- Creator's appeal explanation
- Date of submission
- Current status

---

## Anticipated edge cases

| Edge Case | Reason |
|-----------|--------|
| Short text (1–3 sentences) | There is not enough linguistic information for the detection signals to make a reliable classification.
| Edited AI-generated writing | Human revisions can introduce both human and AI writing characteristics, making the content difficult to classify accurately.
| Formal human writing (e.g., business letters, documentation, academic essays) | These works are intentionally structured, consistent, and predictable, which can resemble AI-generated writing.
| Non-traditional writing (e.g., poetry, song lyrics) | These forms often break conventional grammar, sentence structure, and formatting, reducing the effectiveness of stylometric analysis.
| writing with poor English or grammar | Limited vocabulary or simple sentence construction may resemble patterns sometimes found in AI-generated text, increasing uncertainty.
| Highly tailored AI-generated content | Carefully crafted prompts can produce writing that avoids common AI patterns, making it harder for stylometric heuristics to distinguish from human writing.

---

## False positives

Falsely labeling human work as AI-generated is worse than mistaking AI-generated content as human-made. The system should intentionally reserve the "High confidence AI" label for scores of 0.70 or above. Borderline cases are labeled "Uncertain" rather than "High confidence AI."

---

## API Endpoints

**Submit endpoint**

POST /submit

Request

{
 "content": "...text..."
}

Response

{
 "content_id": 12,
 "classification": "likely_ai",
 "confidence": 0.84,
 "label": "...",
 "status": "classified"
}

**Appeal endpoint**

POST /appeal

Request

{
 "content_id": 12,
 "creator": "Alice",
 "reason": "I wrote this myself."
}

Response

{
 "status": "under_review"
}

---

## Rate Limiting

**Limit:**

10 requests per minute

100 requests per day per user (identified via their IP)

---

## Architecture

**Submission flow**

After a user submits the content, it passes through the Multi-Signal Detection Pipeline, where it is analyzed using two independent signals: LLM-based classification and stylometric heuristics. Each signal produces its own confidence score, which is combined using a weighted average to generate an overall confidence score. The system then assigns the appropriate transparency label based on the confidence threshold for the final score. 

POST /submit
 │
 │ raw text
 |
 ▼
LLM Classification
 │
 │ AI score (0-1)
 |
 ▼
Stylometric Analysis
 │
 │ AI score (0-1)
 |
 ▼
Confidence Calculator
 │
 │ final score
 |
 ▼
Transparency Label
 │
 │ label 
 |
 ▼
Audit Logger
 │
 │ stored record
 |
 ▼
API Response

**Appeal flow**

After a user submits an appeal along with the required information, the system updates the content's status from "classified" to "under review" and creates a corresponding audit log entry. The content remains in the "under review" state until a human reviewer evaluates the appeal and makes a final classification decision. 

POST /appeal
 │
 ▼
Status Update
 │
 ▼
Audit Log
 │
 ▼
Response

---

## AI Tool Plan

Claude will be used to generate code based on the specifications and requirements provided in `planning.md`.

**M3 (submission endpoint + first signal):**
The specs defined in `Detection signals` and the `Architecture` diagram sections will be used to generate code for the Flask app skeleton and the first signal function, and the output will be verified by testing with a few inputs before wiring into the endpoint.

**M4 (second signal + confidence scoring):**
The specs defined in `Detection signals`, `Uncertainty representation`, and the `Architecture` diagram sections will be used to generate code for the second signal function and scoring logic, and perform checks to see if scores vary meaningfully between clearly AI and clearly human text.

**M5 (production layer):**
The specs defined in `Transparency label design`, `Appeals workflow`, and the `Architecture` diagram sections will be used to generate code for label generation logic and the `/appeal` endpoint, and to verify that all three label variants are reachable and that an appeal updates the status correctly.

**Tools to use**

| Component | Tool |
|-----------|------|
| API framework | Flask |
| Detection signal 1 | Groq (llama-3.3-70b-versatile) |
| Detection signal 2 | Stylometric heuristics |
| Rate limiting | Flask-Limiter |
| Audit  | SQLite (built-in) or structured JSON |

---

## Known limitations

| Limitation | Description |
|------------|-------------|
| Stylometrics break down on short texts | Anything under 5 sentences or 60 words bypasses the stylometric signal entirely. It defers to the LLM score alone, making one signal effectively blind, for example, real-world content like tweets, short emails, or brief paragraphs. |
| TTR is unreliable regardless of length | content with a naturally rich vocabulary will score as "human-like" regardless of whether it was AI-generated. |
| The LLM score is non-deterministic | LLM outputs aren't guaranteed to be identical across calls. The same text submitted twice could receive slightly different scores, making the system inconsistent in edge cases near the 0.40 or 0.70 thresholds. |

## Spec reflection

The `uncertainty representation` spec in `planning.md` shaped the structure of the confidence scoring. It defined high certainty as when both signals agree and uncertainty as when they disagree, which made it easier to implement the weighted average to surface disagreement.

**Deviations:**
- `label` field stores full text instead of a short label
- `classification` field renamed to `attribution`
- Stylometric signal is bypassed for short contents
- Defined a weighted combination of stylometric metrics

## AI usage

1. Claude was told to create code based on the specs from `planning.md`. It produced the functional code implementation as specified in the document. I tweaked some values related to the final confidence scoring to provide a more accurate label.

2. Claude was given an error message caused by a command line and was told to identify and resolve the issue. It produced a new command line that can be used in a PowerShell environment. I did not make further changes to the output.