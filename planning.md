# Provenance Guard

---

## Architecture

**Submission flow**

POST /submit
  └── Raw text
  │
  ▼
Multi-Signal Detection Pipeline
  ├── LLM Classification
  ├── Stylometric Heuristics
  └── Signal score
  │
  ▼
Confidence Scoring
  └── Confidence score
  │
  ▼
Transparency Label
  └── Label text
  │
  ▼
Audit Log
  │
  ▼
API Response

**Appeal flow**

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

## Detection signals

1. LLM-based classification (Groq): the model's assessment of whether the text reads as human or AI-generated. Captures semantic and stylistic coherence holistically.

2. Stylometric heuristics: measurable statistical properties that differ between human and AI writing, such as sentence length variance, type-token ratio (vocabulary diversity), punctuation density, or average sentence complexity. AI text tends to be more uniform; human writing is more variable. Computable in pure Python.

A potential blindspot for both signals is that human writing tends to be varied and some written by real humans may exhibit qualities similar or identical to AI written text.

---

## False positives

False positives are a result of the assessment determining a human's work as AI generated, mostly due to their work exhibiting similar qualities to ones made by AI. 