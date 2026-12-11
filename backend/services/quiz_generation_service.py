"""
quiz_generation_service.py
--------------------------
Generates video-specific, transcript-grounded quizzes using OpenAI API.
Includes prompt engineering with strict educational guidelines and an
independent question validation layer.
"""

import re
import json
import logging
import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple
from services.openai_service import openai_service
from services.transcript_service import compute_transcript_hash, transcript_service

logger = logging.getLogger("skillpath.quiz_generation_service")
logger.setLevel(logging.INFO)

PROMPT_VERSION = "v1.2-transcript-grounded"
DEBUG_PROMPT_DIR = Path(__file__).resolve().parent.parent / "qgen" / "_debug_prompts"


def _save_debug_prompt(video_id: str, prompt: str):
    """Saves a sanitized development copy of the OpenAI prompt for debugging."""
    try:
        DEBUG_PROMPT_DIR.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        filepath = DEBUG_PROMPT_DIR / f"prompt_{video_id}_{timestamp}.txt"
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(prompt)
    except Exception as e:
        logger.warning(f"Could not save debug prompt: {e}")


def compute_question_set_hash(questions: List[Dict[str, Any]]) -> str:
    """Computes a SHA-256 digest of question texts and options to detect duplicates."""
    serialized = []
    for q in questions:
        q_text = str(q.get("question", "")).strip().lower()
        opts = [str(o).strip().lower() for o in q.get("options", [])]
        serialized.append(f"{q_text}:::{'|'.join(opts)}")
    blob = "###".join(serialized)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


SYSTEM_PROMPT = """You are an expert educational assessment generator for SkillPath AI.
Your task is to create accurate, diverse, transcript-grounded assessment questions for individual educational videos.

STRICT INSTRUCTIONS:
1. Read and understand the supplied transcript before generating questions.
2. Generate questions exclusively from concepts explained in this video transcript.
3. Do not use information from other videos in the same module.
4. Do not generate generic questions using only the module title or general knowledge.
5. Do not invent facts, definitions, formulas, examples, or explanations.
6. Every correct answer must be demonstrably supported by the supplied transcript.
7. Cover different concepts across the entire video (beginning, middle, and end).
8. Avoid duplicate questions.
9. Avoid questions that test exactly the same concept repeatedly.
10. Match question difficulty to the requested learner level:
    - Beginner (Easy): Definitions, core concepts, direct understanding, clear examples.
    - Intermediate (Medium): Conceptual understanding, relationships between concepts, application of ideas.
    - Advanced (Hard): Multi-step reasoning, scenario-based questions, analysis, and trade-offs.
11. Generate exactly four distinct, plausible answer options per MCQ (labeled with values 'A', 'B', 'C', 'D').
12. Provide exactly one strictly correct answer per MCQ.
13. Include a concise educational explanation for why that option is correct.
14. Include the relevant transcript timestamp in seconds where the concept appears.
15. Include a supporting transcript excerpt (verbatim or near-verbatim quote from the transcript) for every question.
16. If a concept is not covered in the transcript, DO NOT generate questions about it.
17. Generate exactly the requested number of questions. If the transcript cannot support that count, do not invent questions.
18. Do not reveal the correct answer in the question stem.
19. Ensure distractors are plausible but demonstrably incorrect based on the transcript.

OUTPUT REQUIREMENT:
You must return ONLY a clean JSON object conforming strictly to this format:
{
  "video_id": "...",
  "video_title": "...",
  "difficulty": "...",
  "questions": [
    {
      "question_id": "q1",
      "question": "...",
      "options": [
        {"value": "A", "label": "..."},
        {"value": "B", "label": "..."},
        {"value": "C", "label": "..."},
        {"value": "D", "label": "..."}
      ],
      "correct_answer": "B",
      "explanation": "...",
      "difficulty": "beginner",
      "transcript_timestamp": 125.0,
      "supporting_transcript_excerpt": "..."
    }
  ]
}
"""


def _build_user_prompt(
    video_id: str,
    video_title: str,
    module_name: str,
    topic: str,
    difficulty: str,
    question_count: int,
    transcript_text: str,
    chunks: List[Dict[str, Any]]
) -> str:
    """Builds the comprehensive prompt anchored to the transcript and timestamps."""
    # Build a concise timestamped excerpt representation for the model
    sample_excerpts = []
    for c in chunks[:12]:
        start_min = int(c["start"] // 60)
        start_sec = int(c["start"] % 60)
        sample_excerpts.append(f"[{start_min:02d}:{start_sec:02d}] {c['text'][:300]}...")

    excerpts_block = "\n".join(sample_excerpts)

    level_labels = {"beginner": "Easy", "intermediate": "Medium", "advanced": "Hard"}
    prompt = f"""VIDEO CONTEXT:
Video ID: {video_id}
Video Title: {video_title}
Module: {module_name}
Topic: {topic}
Learner Difficulty: {difficulty} ({level_labels.get(difficulty, difficulty)})
Requested Question Count: {question_count}

TIMESTAMPED SECTIONS SUMMARY:
{excerpts_block}

FULL VIDEO TRANSCRIPT:
{transcript_text[:28000]}

Please generate exactly {question_count} high-quality, transcript-grounded multiple-choice questions matching the requested difficulty ({difficulty}). Return strictly valid JSON."""
    return prompt


class QuestionValidationError(Exception):
    """Raised when a generated question fails strict validation criteria."""
    pass


def validate_question(
    q: Dict[str, Any],
    transcript_lower: str,
    video_duration: float = 0.0
) -> Tuple[bool, Optional[str]]:
    """
    Validates a single question against strict quality and grounding checks:
    - Question is nonempty.
    - Exactly four options exist.
    - Option labels are unique.
    - Exactly one correct answer exists and references an option value.
    - Explanation is nonempty.
    - Supporting transcript excerpt is present and traceable to transcript.
    - Timestamp is reasonable (within video duration if known).
    """
    stem = str(q.get("question", "")).strip()
    if not stem or len(stem) < 8:
        return False, "Question stem is empty or too short."

    options = q.get("options", [])
    if not isinstance(options, list) or len(options) != 4:
        return False, f"Question must have exactly 4 options; found {len(options) if isinstance(options, list) else 0}."

    opt_values = set()
    opt_labels = set()
    for opt in options:
        if not isinstance(opt, dict):
            return False, "Option must be a dictionary with 'value' and 'label'."
        val = str(opt.get("value", "")).strip().upper()
        lbl = str(opt.get("label", "")).strip()
        if not val or not lbl:
            return False, "Option value and label must both be non-empty."
        opt_values.add(val)
        opt_labels.add(lbl.lower())

    if opt_values != {"A", "B", "C", "D"} or len(opt_labels) != 4:
        return False, "All four option labels must be unique and option values distinct."

    correct = str(q.get("correct_answer", "")).strip().upper()
    if not correct:
        return False, "Correct answer must be specified."

    # If correct is given as label instead of value (e.g. "A"), resolve it
    if correct not in opt_values:
        # Check if correct answer text matches an option label
        matching_val = None
        for opt in options:
            if opt.get("label", "").strip().lower() == correct.lower():
                matching_val = opt.get("value", "").upper()
                break
        if matching_val:
            q["correct_answer"] = matching_val
            correct = matching_val
        else:
            return False, f"Correct answer '{correct}' is not among option values {opt_values}."

    explanation = str(q.get("explanation", "")).strip()
    if not explanation or len(explanation) < 8 or len(explanation) > 500:
        return False, "Explanation is missing, too brief, or too long."

    # Supporting excerpt check
    excerpt = str(q.get("supporting_transcript_excerpt", "")).strip()
    if not excerpt:
        return False, "Supporting transcript excerpt is missing."

    # Traceability check: verify excerpt keywords appear in transcript
    # Clean excerpt words
    excerpt_words = [w for w in re.findall(r'[a-zA-Z0-9]+', excerpt.lower()) if len(w) > 3]
    if not excerpt_words:
        return False, "Supporting transcript excerpt does not contain traceable text."
    matches = sum(1 for w in excerpt_words if w in transcript_lower)
    overlap_ratio = matches / len(excerpt_words)
    if overlap_ratio < 0.6:
        return False, f"Supporting excerpt is not traceable to the supplied transcript ({overlap_ratio:.0%} keyword match)."

    meaningful_stem_words = {
        word for word in re.findall(r"[a-zA-Z0-9]+", stem.lower())
        if len(word) > 4 and word not in {
            "which", "where", "what", "when", "whose", "about", "video",
            "according", "following", "correct", "statement", "described", "explain"
        }
    }
    if meaningful_stem_words and not meaningful_stem_words.intersection(excerpt_words):
        return False, "Question stem is not grounded in its supporting transcript excerpt."

    # Timestamp check
    ts = q.get("transcript_timestamp")
    if ts is not None:
        try:
            ts_val = float(ts)
            if ts_val < 0.0:
                q["transcript_timestamp"] = 0.0
            elif video_duration > 0 and ts_val > (video_duration + 120.0):
                # Clamp or adjust if beyond duration
                q["transcript_timestamp"] = min(ts_val, video_duration)
        except (ValueError, TypeError):
            q["transcript_timestamp"] = 0.0

    return True, None


def validate_and_filter_quiz(
    raw_quiz_data: Dict[str, Any],
    transcript_text: str,
    video_duration: float = 0.0,
    min_required: int = 5
) -> Dict[str, Any]:
    """
    Validates all questions in a generated quiz.
    Filters out invalid questions and deduplicates.
    """
    transcript_lower = transcript_text.lower()
    questions = raw_quiz_data.get("questions", [])
    valid_questions = []
    seen_stems = set()

    for idx, q in enumerate(questions):
        if not isinstance(q, dict):
            logger.warning(f"[Validation Filter] Discarding Q{idx + 1}: question must be a JSON object.")
            continue
        is_valid, reason = validate_question(q, transcript_lower, video_duration)
        if not is_valid:
            logger.warning(f"[Validation Filter] Discarding Q{idx + 1}: {reason}")
            continue

        normalized_stem = re.sub(r'\W+', '', q["question"].lower())
        if normalized_stem in seen_stems:
            logger.warning(f"[Validation Filter] Discarding duplicate question: '{q['question'][:50]}...'")
            continue

        seen_stems.add(normalized_stem)
        valid_questions.append(q)

    logger.info(f"[Validation Summary] {len(valid_questions)} of {len(questions)} questions passed strict validation.")
    raw_quiz_data["questions"] = valid_questions
    return raw_quiz_data


def format_quiz_for_client(quiz_payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Converts structured quiz questions into format compatible with existing QuizView
    (options list, correctAnswer string, question id).
    """
    raw_questions = quiz_payload.get("questions", [])
    client_questions = []
    internal_questions = []

    for idx, q in enumerate(raw_questions):
        # Extract options into list of strings
        options_list = []
        correct_answer_text = q.get("correctAnswer") or ""
        correct_val = str(q.get("correct_answer") or q.get("correctAnswer") or "A").strip()

        for opt in q.get("options", []):
            if isinstance(opt, dict):
                label = str(opt.get("label", "")).strip()
                val = str(opt.get("value", "")).strip().upper()
                options_list.append(label)
                if val == correct_val.upper() or label == correct_val:
                    correct_answer_text = label
            else:
                label = str(opt).strip()
                options_list.append(label)
                if label == correct_val or (correct_val and label.upper() == correct_val.upper()):
                    correct_answer_text = label

        if not correct_answer_text and options_list:
            correct_answer_text = options_list[0]

        # For student taking the quiz (answers hidden)
        client_questions.append({
            "id": idx,
            "question_id": q.get("question_id", f"q{idx + 1}"),
            "question": q.get("question"),
            "options": options_list,
            "difficulty": q.get("difficulty", quiz_payload.get("difficulty", "beginner")),
            "transcript_timestamp": q.get("transcript_timestamp", 0.0),
            "supporting_transcript_excerpt": q.get("supporting_transcript_excerpt", "")
        })

        # For grading and Redis session
        internal_questions.append({
            "id": idx,
            "question_id": q.get("question_id", f"q{idx + 1}"),
            "question": q.get("question"),
            "options": options_list,
            "correctAnswer": correct_answer_text,
            "correct_value": correct_val,
            "difficulty": q.get("difficulty", quiz_payload.get("difficulty", "beginner")),
            "explanation": q.get("explanation", f"Correct answer is {correct_answer_text}."),
            "transcript_timestamp": q.get("transcript_timestamp", 0.0),
            "supporting_transcript_excerpt": q.get("supporting_transcript_excerpt", "")
        })

    return {
        "video_id": quiz_payload.get("video_id"),
        "video_title": quiz_payload.get("video_title"),
        "difficulty": quiz_payload.get("difficulty"),
        "total_questions": len(client_questions),
        "questions": client_questions,
        "_internal_questions": internal_questions
    }


def generate_video_quiz(
    video_id: str,
    video_title: str,
    module_key: str,
    transcript_data: Dict[str, Any],
    difficulty: str = "beginner",
    question_count: int = 15,
    topic: str = "General"
) -> Dict[str, Any]:
    """
    Generates, validates, and formats a complete video-specific quiz.
    """
    if question_count != 15:
        raise ValueError("Video quizzes must contain exactly 15 questions.")

    transcript_text = transcript_data.get("transcript", "")
    if not transcript_text or len(transcript_text.strip()) < 50:
        raise ValueError(f"Cannot generate quiz without valid transcript (length >= 50 chars) for video '{video_id}'.")

    # 1. Chunk transcript for timestamped sections
    chunks = transcript_service.chunk_transcript(transcript_data)
    video_duration = transcript_data.get("estimated_duration_seconds", 0.0)

    # 2. Build strict educational prompt
    user_prompt = _build_user_prompt(
        video_id=video_id,
        video_title=video_title,
        module_name=module_key,
        topic=topic,
        difficulty=difficulty,
        question_count=question_count,
        transcript_text=transcript_text,
        chunks=chunks
    )

    # Save sanitized development copy of prompt for debugging
    _save_debug_prompt(video_id, user_prompt)

    # Retry once when the model returns valid JSON with an invalid/incomplete schema.
    validation_error = None
    for attempt in range(1, 3):
        logger.info(
            f"[Video Quiz Gen] Requesting {question_count} questions for "
            f"video '{video_id}' at '{difficulty}' (attempt {attempt}/2)..."
        )
        attempt_prompt = user_prompt
        if validation_error:
            attempt_prompt += (
                f"\nYour previous response failed validation: {validation_error} "
                "Regenerate the entire quiz and correct this issue."
            )
        gen_result = openai_service.generate_structured_quiz(
            prompt=attempt_prompt,
            system_prompt=SYSTEM_PROMPT,
            temperature=0.25
        )

        raw_data = gen_result.get("data", {})
        if not isinstance(raw_data, dict) or not isinstance(raw_data.get("questions"), list):
            validation_error = "LLM response must contain a questions array."
            continue

        raw_data["video_id"] = video_id
        raw_data["video_title"] = video_title
        raw_data["difficulty"] = difficulty
        validated_quiz = validate_and_filter_quiz(
            raw_quiz_data=raw_data,
            transcript_text=transcript_text,
            video_duration=video_duration
        )
        if len(validated_quiz["questions"]) == question_count:
            break
        validation_error = (
            f"LLM returned {len(validated_quiz['questions'])} valid questions; "
            f"exactly {question_count} are required."
        )
    else:
        raise QuestionValidationError(
            f"Could not generate a valid 15-question quiz for video '{video_id}': {validation_error}"
        )

    for question in validated_quiz["questions"]:
        question["difficulty"] = difficulty

    # 5. Format for client and session grading
    formatted = format_quiz_for_client(validated_quiz)
    formatted["transcript_hash"] = compute_transcript_hash(transcript_text)
    formatted["model_used"] = gen_result.get("model")
    formatted["prompt_version"] = PROMPT_VERSION
    formatted["generation_duration_seconds"] = gen_result.get("duration_seconds")
    formatted["token_usage"] = gen_result.get("usage")
    formatted["question_set_hash"] = compute_question_set_hash(formatted.get("questions", []))

    return formatted
