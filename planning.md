# Provenance Guard

---

## Detection signals

1. LLM-based classification (Groq): the model's assessment of whether the text reads as human or AI-generated. Captures semantic and stylistic coherence holistically. LLM-based classification may be influenced by writing style rather than actual provenance.

2. Stylometric heuristics: measurable statistical properties that differ between human and AI writing, such as sentence length variance, type-token ratio (vocabulary diversity), punctuation density, or average sentence complexity. AI text tends to be more uniform; human writing is more variable. Computable in pure Python. Stylometric heuristics can misclassify texts that naturally exhibit low vocabulary diversity or consistent sentence structure.

Neither signal can independantly reliably determine authorship of a written work. Human writing tends to vary widely, and some human-made written works may exhibit qualities similar or identical to those of AI-generated text. Skilled human writers may produce polished, uniform prose that resembles AI-generated text, and AI-generated text can be edited to appear more human.

Both signals' output a score measuring the likelihood of the provided text being AI-generated from 0.0 (least likely) to 1.0 (most likely). Then the weighted average will be computed from both signals' outputs for the final confidence score,

---

## Uncertainty representation

The confidence score represents how confident the system is that the provided text is AI-generated. The score is based on the combined outputs of all detection signals. High certainty means that both signals agree that it is made by either human or AI and undertanty is when both signals do not agree with each other. 

0.0 = strong evidence that it is written by a human

0.6 = uncertain evidence, signals do not agree with each other

1.0 = strong evidence that it is AI-generated

Each signal will generate an AI likelihood score from 0.0 to 1.0, Then the weighted average will be computed using the formula: final score = (0.6 * LLM score) + (0.4 * stylometric score)

The LLM score has greater influence on the final score because LLM-based classification evaluates using semantic and stylistic patterns that cannot be captured by simple statistical features, while stylometric heuristics provide an independent structural signal that helps balance the LLM's judgment.

| Score threshold | Label |
|-----------------|-------|
| 0.00 - 0.39 | High confidence human |
| 0.40 - 0.69 | Uncertain |
| 0.70 - 1.00 | High confidence AI |

---

## Transparency label design

**AI-generated conclusion**

Label: High confidence AI

Analysis found strong evidence that the content was generated or substantially assisted by AI. This assessment is based on multiple detection signals and is not a definitive determination.

**Human conclusion**

Label: High confidence human

Analysis found strong evidence that the content was written by a human author. This assessment is based on multiple detection signals and is not a definitive determination.

**Uncertain conclusion**

Label: Uncertain

Analysis could not confidently determine whether the content is human or AI genreated. The available evidence is mixed or inconclusive.

---

## Appeals workflow

**Who can submit an appeal**

Only the creator of the original content can submit an appeal for their work's evaluation result.

**Required information**

1. A form of identification (e.g. name, title, id, etc.) of the work
2. Name of creator or author
3. A short explanation of why the appealer believes the classification is incorrect 

A timestamp at the time of the appeal's submission is included with the provided information.

**When an appeal is recieved**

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
| Writing with poor English or grammar | Limited vocabulary or simple sentence construction may resemble patterns sometimes found in AI-generated text, increasing uncertainty.
| Highly tailored AI-generated content | Carefully crafted prompts can produce writing that avoids common AI patterns, making it harder for stylometric heuristics to distinguish from human writing.

---

## Architecture

**Submission flow**

After a user submits the content, it passes through the Multi-Signal Detection Pipeline, where it is analyzed using two independent signals: LLM-based classification and stylometric heuristics. Each signal produces its own confidence score, which is combined using a weighted average to generate an overall confidence score. The system then assigns the appropriate transparency label based on the confidence threshold the final score falls within. 

POST /submit
  ├── Raw text
  │
  ▼
Multi-Signal Detection Pipeline
  ├── LLM-based Classification
  ├── Stylometric Heuristics
  │
  ▼
Confidence Scoring
  ├── Weighted confidence score
  │
  ▼
Transparency Label
  ├── Label
  │
  ▼
Audit Log
  │
  ▼
API Response

**Appeal flow**

After a user submits an appeal along with the required information, the system updates the content's status from "classified" to "under review" and creates a corresponding audit log entry. The content remains in the "under review" state until a human reviewer evaluates the appeal and makes a final decision for its classification. 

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

Claude will be used to generate the code using the specifications and requirements provided in `planning.md`.

**M3 (submission endpoint + first signal):**
The specs defined in `Detection signals` and the `Architecture` diagram sections will be used to generate code for the Flask app skeleton and the first signal function, and the output will be verified by testing with a few inputs before wiring into the endpoint.

**M4 (second signal + confidence scoring):**
The specs defined in `Detection signals`, `Uncertainty representation`, and the `Architecture` diagram sections will be used to generate code for the second signal function and scoring logic, and perform checks to see if scores vary meaningfully between clearly AI and clearly human text.

**M5 (production layer):**
The specs defined in `Transparency label design`, `Appeals workflow`, and the `Architecture` diagram sections will be used to generate code for label generation logic and the `/appeal` endpoint, and verify them by testing all three label variants are reachable and that an appeal updates status correctly.

**Tools to use**

| Component | Tool |
|-----------|------|
| API framework | Flask
| Detection signal 1 | Groq (llama-3.3-70b-versatile) |
| Detection signal 2 | Stylometric heuristics |
| Rate limiting | Flask-Limiter |
| Audit  | SQLite (built-in) or structured JSON |