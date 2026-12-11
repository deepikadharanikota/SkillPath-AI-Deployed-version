"""
quiz.py
-------
Router for Groq-powered adaptive quiz generation, strict video-completion gating,
grading with score and explanation breakdown, and dynamic ability adaptation.
"""

import os
import json
import uuid
import logging
import re
from datetime import datetime, timezone
from typing import Dict, List, Optional
import httpx
from fastapi import APIRouter, Depends, HTTPException, Header
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func, text
from pydantic import BaseModel

from database import get_db
from redis_client import get_session, redis_client
import models
from data import TOPICS, MODULE_KEYS, MODULE_STRUCTURE, VIDEO_DB
from roles_config import get_topic_syllabus, DSA_MODULE_KEYS, DSA_MODULE_ALIASES
from skills_service import record_active_learning_day
from services.openai_service import openai_service
from services.transcript_service import (
    transcript_service,
    extract_video_id,
    compute_transcript_hash,
    TranscriptUnavailableError
)
from services.quiz_generation_service import (
    generate_video_quiz,
    format_quiz_for_client,
    PROMPT_VERSION,
    compute_question_set_hash
)
from agent_utils import adapt_difficulty
from environment import build_state, decode_action

router = APIRouter()
video_router = APIRouter()

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = "llama-3.3-70b-versatile"

DIFFICULTY_MAP = {
    "beginner": "easy",
    "intermediate": "medium",
    "advanced": "hard"
}

from auth_utils import get_current_user

async def _generate_groq_quiz_questions(
    topic: str,
    module: str,
    difficulty: str,
    target_role: str = "DevOps Engineer",
    existing_skills: List[str] = None,
    skill_gaps: List[str] = None,
    language: Optional[str] = None,
    user_ability: float = 0.5,
    performance: str = "average"
) -> List[Dict]:
    """Generates exactly 15 tailored quiz questions via Groq API strictly relevant to the topic and target role."""
    if not GROQ_API_KEY:
        return []

    skills_str = ", ".join(existing_skills or []) or "None listed"
    gaps_str = ", ".join(skill_gaps or []) or "None identified"

    # Fetch syllabus focus and subtopics for this module
    syl_info = get_topic_syllabus(topic) or {}
    mod_info = syl_info.get("modules", {}).get(module, {})
    mod_title = mod_info.get("title", f"Module: {module.capitalize()}")
    mod_focus = mod_info.get("focus", "")
    subtopics_list = ", ".join(mod_info.get("subtopics", []))

    VALID_DSA_LANG_MAP = {
        "c": "C",
        "cpp": "C++",
        "c++": "C++",
        "python": "Python",
        "java": "Java"
    }

    is_dsa = topic in ("Data Structures & Algorithms", "DSA")
    effective_lang = VALID_DSA_LANG_MAP.get(str(language).lower(), "Python") if (is_dsa or language) else None
    other_languages = [l for l in ["C", "C++", "Python", "Java"] if l != effective_lang] if effective_lang else []

    dsa_header = ""
    if is_dsa and effective_lang:
        dsa_header = f"""
Domain: DSA
Topic: {topic}
Programming Language: {effective_lang}
User Ability: {user_ability}
Difficulty: {difficulty.capitalize()}
Previous Performance: {performance}

CRITICAL PROGRAMMING LANGUAGE REQUIREMENT:
Generate a 15-question DSA quiz on {topic} ({mod_title}).
Language: {effective_lang}
Difficulty: {difficulty.capitalize()}
User Ability: {user_ability}

Use {effective_lang} syntax and {effective_lang} code examples.
Do not use {', '.join(other_languages)}, JavaScript, TypeScript, C#, Go, Rust, Kotlin, or any other language.
"""

    prompt = f"""You are a senior technical examiner for SkillPath AI. Generate a rigorous, adaptive 15-question multiple choice quiz for:
Topic: {topic}
Module: {mod_title}
Module Focus: {mod_focus or module.capitalize()}
Module Subtopics: {subtopics_list or 'Core engineering principles'}
Difficulty Level: {difficulty.capitalize()}
{dsa_header}
Learner Context:
- Target Career Role: {target_role}
- Current Skills: {skills_str}
- Identified Skill Gaps: {gaps_str}

CRITICAL RULES:
1. Generate EXACTLY 15 distinct, high-quality questions (numbered 1 to 15).
2. ALL 15 questions MUST test practical knowledge of '{topic}', specifically contextualized to the duties of a '{target_role}'.
3. DO NOT ask questions about unrelated domains (e.g., if Topic is Docker, DO NOT ask about HTML, CSS, or Machine Learning; test Dockerfiles, volumes, compose, and containers).
4. Difficulty distribution: 5 beginner/easy, 5 intermediate/medium, and 5 advanced/hard questions matching the {difficulty.capitalize()} level progression.
5. Each question MUST have exactly 4 distinct options.
6. Exactly one option must be the strictly correct answer.
7. Provide a clear, educational explanation for why that option is correct.
8. Return ONLY a valid JSON array of 15 objects with no markdown fences, no backticks, and no extra text.
{f"9. For all code questions and syntax, strictly use {effective_lang} syntax and {effective_lang} code examples. Do not use {', '.join(other_languages)}, JavaScript, TypeScript, C#, Go, Rust, Kotlin, or any other language." if (is_dsa and effective_lang) else ""}

JSON format:
[
  {{
    "question": "Clear technical question prompt here",
    "options": ["Option A", "Option B", "Option C", "Option D"],
    "correctAnswer": "Exact matching string of correct option",
    "difficulty": "{difficulty}",
    "explanation": "Detailed explanation of why this answer is correct."
  }}
]"""

    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.post(
                GROQ_API_URL,
                headers={
                    "Authorization": f"Bearer {GROQ_API_KEY}",
                    "Content-Type": "application/json"
                },
                json={
                    "model": GROQ_MODEL,
                    "messages": [
                        {"role": "system", "content": "You output only clean, valid JSON array containing exactly 15 quiz objects."},
                        {"role": "user", "content": prompt}
                    ],
                    "temperature": 0.4,
                    "max_tokens": 3200
                }
            )

        if resp.status_code == 200:
            data = resp.json()
            content = data["choices"][0]["message"]["content"].strip()
            if content.startswith("```json"):
                content = content[7:]
            if content.startswith("```"):
                content = content[3:]
            if content.endswith("```"):
                content = content[:-3]
            parsed = json.loads(content.strip())
            if isinstance(parsed, list):
                valid_questions = []
                for q in parsed:
                    if "question" in q and "options" in q and "correctAnswer" in q:
                        opts = [str(o) for o in q["options"]]
                        if q["correctAnswer"] in opts and len(opts) == 4:
                            valid_questions.append({
                                "question": q["question"],
                                "options": opts,
                                "correctAnswer": q["correctAnswer"],
                                "difficulty": q.get("difficulty", difficulty),
                                "explanation": q.get("explanation", "Correct answer based on course concepts.")
                            })
                if len(valid_questions) >= 10:
                    return valid_questions
    except Exception as e:
        logging.warning(f"Groq quiz generation exception: {e}")

    return []

def build_quiz_cache_key(
    video_id: str,
    transcript_hash: str,
    difficulty: str,
    model_version: str,
    prompt_version: str = PROMPT_VERSION,
    question_count: int = 15
) -> str:
    """Cache quiz variants under the complete video/transcript identity."""
    clean_id = extract_video_id(video_id)
    thash = (transcript_hash or "").lower()
    if len(thash) != 64:
        raise ValueError("A full SHA-256 transcript hash is required for video quiz caching.")
    return f"vquiz:{clean_id}:{thash}:{difficulty}:{model_version}:{prompt_version}:q{question_count}"


def _select_difficulty_from_history(
    topic: str,
    history: List[models.QuizHistory],
    fatigue: float,
) -> str:
    """Let the trained DQN select difficulty from this user's existing RL state inputs."""
    topic_scores: Dict[str, List[float]] = {}
    recent_scores = []
    for attempt in reversed(history):
        score = attempt.percentage if attempt.percentage is not None else attempt.quiz_score
        if score is None:
            continue
        score = float(score)
        recent_scores.append(score)
        if attempt.topic:
            topic_scores.setdefault(attempt.topic, []).append(score)

    response_times = [
        float(attempt.response_time_seconds) / max(int(attempt.total_questions or 1), 1)
        for attempt in history[:3]
        if attempt.response_time_seconds is not None
    ]
    response_time_fatigue = (
        min(1.0, sum(response_times) / len(response_times) / 30.0)
        if response_times else 0.0
    )
    topic_mastery = {
        name: sum(scores) / len(scores) / 100.0
        for name, scores in topic_scores.items()
    }
    state = build_state(topic_mastery, recent_scores[-3:], max(fatigue, response_time_fatigue))
    from routers.learning import agent

    action, _ = agent.act(state, explore=False)
    _, rl_difficulty = decode_action(action)

    # Keep the existing recommender's explainable 3-attempt adaptation guard.
    topic_history = [
        {"topic": attempt.topic, "quizScore": float(
            attempt.percentage if attempt.percentage is not None else attempt.quiz_score or 0
        )}
        for attempt in reversed(history)
        if attempt.topic == topic
    ][-3:]
    return adapt_difficulty(topic, topic_history, rl_difficulty)


def _quiz_variants(stored_questions, stored_difficulty: str) -> Dict[str, List[Dict]]:
    """Read both the legacy array format and the versioned per-difficulty format."""
    if isinstance(stored_questions, dict):
        variants = stored_questions.get("variants", {})
        return dict(variants) if isinstance(variants, dict) else {}
    if isinstance(stored_questions, list) and stored_difficulty:
        return {stored_difficulty: stored_questions}
    return {}


def _valid_cached_questions(questions, transcript_text: str) -> bool:
    if not isinstance(questions, list) or len(questions) != 15:
        return False
    transcript_words = set(re.findall(r"[a-zA-Z0-9]+", transcript_text.lower()))
    seen_stems = set()
    for question in questions:
        if not isinstance(question, dict):
            return False
        options = question.get("options")
        correct_answer = question.get("correctAnswer")
        stem = str(question.get("question", "")).strip()
        normalized_stem = re.sub(r"\W+", "", stem.lower())
        excerpt = str(question.get("supporting_transcript_excerpt", "")).strip()
        excerpt_words = [
            word for word in re.findall(r"[a-zA-Z0-9]+", excerpt.lower())
            if len(word) > 3
        ]
        if (
            not stem
            or normalized_stem in seen_stems
            or not excerpt_words
            or not isinstance(options, list)
            or len(options) != 4
            or len({str(option).strip().lower() for option in options}) != 4
            or not correct_answer
            or str(correct_answer).strip().lower()
            not in {str(option).strip().lower() for option in options}
            or not str(question.get("explanation", "")).strip()
            or len(str(question.get("explanation", "")).strip()) > 500
            or sum(word in transcript_words for word in excerpt_words) / len(excerpt_words) < 0.6
        ):
            return False
        meaningful_stem_words = {
            word for word in re.findall(r"[a-zA-Z0-9]+", stem.lower())
            if len(word) > 4 and word not in {
                "which", "where", "what", "when", "whose", "about", "video",
                "according", "following", "correct", "statement", "described",
                "question", "transcript", "explained", "explain", "section", "item"
            }
        }
        if meaningful_stem_words and not meaningful_stem_words.intersection(excerpt_words):
            return False
        seen_stems.add(normalized_stem)
    return True


async def _get_rl_selected_difficulty(
    db: AsyncSession,
    user: models.User,
    user_state: models.UserState,
    topic: str
) -> str:
    history_result = await db.execute(
        select(models.QuizHistory)
        .filter(models.QuizHistory.user_id == user.id)
        .order_by(models.QuizHistory.id.desc())
        .limit(30)
    )
    history = history_result.scalars().all()
    return _select_difficulty_from_history(topic, history, float(user_state.fatigue or 0.0))


def log_quiz_diagnostic(
    user_id: Any,
    module_key: str,
    video_id: str,
    video_title: str,
    transcript_char_count: int,
    transcript_hash: str,
    transcript_preview: str,
    model_name: str,
    prompt_version: str,
    cache_key: str,
    from_cache: bool,
    db_record_id: Any,
    question_count: int,
    question_set_hash: str
):
    """Logs standardized diagnostic audit event for every quiz generation or retrieval."""
    is_dev = os.getenv("ENVIRONMENT", "development").lower() in ("development", "dev", "local", "test")
    log_data = {
        "event": "QUIZ_GENERATION_DIAGNOSTIC",
        "user_id_safe": f"user_{user_id}",
        "module_key": module_key,
        "video_id": video_id,
        "video_title": video_title,
        "transcript_char_count": transcript_char_count,
        "transcript_sha256": transcript_hash,
        "transcript_first_300": transcript_preview[:300] if is_dev else "[REDACTED_PROD]",
        "openai_model": model_name,
        "prompt_version": prompt_version,
        "quiz_cache_key": cache_key,
        "retrieved_from_cache": from_cache,
        "db_record_id": db_record_id,
        "question_count": question_count,
        "question_set_hash": question_set_hash
    }
    logging.info(f"[DIAGNOSTIC] {json.dumps(log_data)}")


async def get_or_generate_video_quiz_flow(
    video_id: str,
    video_title: str,
    topic: str,
    module_key: str,
    difficulty: str,
    db: AsyncSession,
    user_id: Any = "anonymous",
    question_count: int = 15,
    force_regenerate: bool = False
) -> Dict[str, Any]:
    """
    Bulletproof video-specific quiz generation & caching pipeline:
    1. Extracts and validates clean YouTube video ID.
    2. Fetches exact transcript and computes SHA-256 hash FIRST.
    3. Identifies the quiz by the complete (video_id, transcript_hash) pair.
    4. Reuses the matching difficulty variant from Redis or the single database identity row.
    5. On cache miss or transcript update, invokes OpenAI with ground-truth transcript.
    6. Stores newly generated questions with all metadata in Supabase PostgreSQL & Redis.
    7. Emits structured diagnostic log without leaking credentials.
    """
    clean_vid = extract_video_id(video_id)
    if not clean_vid:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid YouTube video ID or URL: '{video_id}'"
        )

    # 1. Refresh the selected video's transcript before looking up its quiz identity.
    try:
        transcript_data = transcript_service.fetch_video_transcript(
            clean_vid,
            video_title=video_title,
            force_refresh=True
        )
    except TranscriptUnavailableError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to extract transcript for video '{clean_vid}': {e}"
        )

    transcript_text = transcript_data.get("transcript", "")
    if not isinstance(transcript_text, str) or len(transcript_text.strip()) < 50:
        raise HTTPException(status_code=400, detail=f"Video '{clean_vid}' has no usable transcript.")
    transcript_hash = compute_transcript_hash(transcript_text)
    transcript_data["transcript_hash"] = transcript_hash
    transcript_char_count = len(transcript_text)

    # 2. Resolve video title if missing
    eff_title = video_title or transcript_data.get("video_title", "")
    if not eff_title:
        topic_vids = VIDEO_DB.get(topic, {}).get(difficulty, {}).get(module_key, [])
        for v in topic_vids:
            if v.get("url") and clean_vid in v.get("url"):
                eff_title = v.get("title", "")
                break
    if not eff_title:
        eff_title = f"{topic} ({module_key.capitalize()}) - Video {clean_vid}"

    model_name = openai_service.model_name
    prompt_version = PROMPT_VERSION

    # 3. Construct deterministic multi-attribute cache key
    cache_key = build_quiz_cache_key(
        video_id=clean_vid,
        transcript_hash=transcript_hash,
        difficulty=difficulty,
        model_version=model_name,
        prompt_version=prompt_version,
        question_count=question_count
    )

    if question_count != 15:
        raise HTTPException(status_code=422, detail="Video quizzes must contain exactly 15 questions.")

    # 4. Check the difficulty-variant cache (always scoped to the complete identity).
    if not force_regenerate:
        try:
            redis_cached = await redis_client.get(cache_key)
            if redis_cached:
                cached_data = json.loads(redis_cached)
                if (
                    cached_data.get("video_id") == clean_vid
                    and cached_data.get("transcript_hash") == transcript_hash
                    and cached_data.get("difficulty") == difficulty
                    and _valid_cached_questions(cached_data.get("_internal_questions"), transcript_text)
                    and len(cached_data.get("questions", [])) == question_count
                ):
                    q_set_hash = compute_question_set_hash(cached_data.get("questions", []))
                    log_quiz_diagnostic(
                        user_id=user_id,
                        module_key=module_key,
                        video_id=clean_vid,
                        video_title=eff_title,
                        transcript_char_count=transcript_char_count,
                        transcript_hash=transcript_hash,
                        transcript_preview=transcript_text[:300],
                        model_name=model_name,
                        prompt_version=prompt_version,
                        cache_key=cache_key,
                        from_cache=True,
                        db_record_id="redis_hit",
                        question_count=len(cached_data.get("questions", [])),
                        question_set_hash=q_set_hash
                    )
                    cached_data["from_cache"] = True
                    return cached_data
        except Exception as redis_err:
            logging.warning(f"Redis cache lookup error: {redis_err}")

    # Serialize misses for this identity so concurrent requests cannot insert
    # competing quiz records or call the LLM repeatedly for the same variant.
    if db.get_bind().dialect.name == "postgresql":
        try:
            await db.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:identity_key), 0)"),
                {"identity_key": f"{clean_vid}:{transcript_hash}"}
            )
        except Exception as lock_error:
            await db.rollback()
            raise HTTPException(status_code=503, detail="Quiz generation is temporarily unavailable.") from lock_error

    result = await db.execute(
        select(models.VideoQuiz).filter(
            models.VideoQuiz.video_id == clean_vid,
            models.VideoQuiz.transcript_hash == transcript_hash
        )
    )
    cached = result.scalars().first()
    variants = _quiz_variants(cached.questions, cached.difficulty) if cached else {}

    # A cached bank is reusable only if it is complete and belongs to this difficulty.
    cached_questions = variants.get(difficulty)
    if not force_regenerate and _valid_cached_questions(cached_questions, transcript_text):
        formatted = format_quiz_for_client({
            "video_id": clean_vid,
            "video_title": cached.video_title or eff_title,
            "difficulty": difficulty,
            "questions": cached_questions
        })
        formatted["transcript_hash"] = transcript_hash
        formatted["from_cache"] = True
        formatted["db_record_id"] = cached.id
        formatted["cache_key"] = cache_key
        formatted["prompt_version"] = cached.prompt_version or prompt_version
        formatted["model_used"] = cached.model_version or model_name
        q_set_hash = compute_question_set_hash(formatted.get("questions", []))
        log_quiz_diagnostic(
            user_id=user_id,
            module_key=module_key,
            video_id=clean_vid,
            video_title=eff_title,
            transcript_char_count=transcript_char_count,
            transcript_hash=transcript_hash,
            transcript_preview=transcript_text[:300],
            model_name=model_name,
            prompt_version=prompt_version,
            cache_key=cache_key,
            from_cache=True,
            db_record_id=cached.id,
            question_count=len(formatted.get("questions", [])),
            question_set_hash=q_set_hash
        )
        await db.commit()
        try:
            await redis_client.set(cache_key, json.dumps(formatted), ex=86400 * 7)
        except Exception as redis_err:
            logging.warning(f"Failed to warm quiz cache: {redis_err}")
        return formatted

    # 5. Cache miss: generate only from this video's transcript at the RL-selected level.
    try:
        gen_quiz = generate_video_quiz(
            video_id=clean_vid,
            video_title=eff_title,
            module_key=module_key,
            transcript_data=transcript_data,
            difficulty=difficulty,
            question_count=question_count,
            topic=topic
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except RuntimeError as e:
        err_msg = str(e)
        if "quota" in err_msg.lower() or "credits" in err_msg.lower():
            raise HTTPException(status_code=429, detail=err_msg)
        raise HTTPException(status_code=500, detail=f"OpenAI generation error: {e}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to generate quiz: {e}")

    if len(gen_quiz.get("questions", [])) != question_count or not _valid_cached_questions(
        gen_quiz.get("_internal_questions"), transcript_text
    ):
        raise HTTPException(status_code=502, detail="LLM did not return a complete valid 15-question quiz.")

    variants[difficulty] = gen_quiz["_internal_questions"]
    now_iso = datetime.now(timezone.utc).isoformat()
    if cached:
        db_quiz = cached
        db_quiz.video_title = eff_title
        db_quiz.module_key = module_key
        db_quiz.topic = topic
        db_quiz.difficulty = difficulty
        db_quiz.prompt_version = prompt_version
        db_quiz.model_version = model_name
        db_quiz.question_count = question_count
        db_quiz.cache_key = cache_key
        db_quiz.questions = {"variants": variants}
        db_quiz.updated_at = now_iso
    else:
        version_result = await db.execute(
            select(func.max(models.VideoQuiz.version)).filter(models.VideoQuiz.video_id == clean_vid)
        )
        next_version = (version_result.scalar() or 0) + 1
        db_quiz = models.VideoQuiz(
            video_id=clean_vid,
            video_title=eff_title,
            module_key=module_key,
            topic=topic,
            transcript_hash=transcript_hash,
            difficulty=difficulty,
            version=next_version,
            prompt_version=prompt_version,
            model_version=model_name,
            question_count=question_count,
            cache_key=cache_key,
            questions={"variants": variants},
            created_at=now_iso,
            updated_at=now_iso
        )
        db.add(db_quiz)
    await db.commit()
    await db.refresh(db_quiz)

    gen_quiz["db_record_id"] = db_quiz.id
    gen_quiz["cache_key"] = cache_key
    gen_quiz["from_cache"] = False
    gen_quiz["prompt_version"] = prompt_version
    gen_quiz["model_used"] = model_name

    # 8. Store in Redis cache
    try:
        await redis_client.set(cache_key, json.dumps(gen_quiz), ex=86400 * 7)
    except Exception as e:
        logging.warning(f"Failed to cache generated quiz in Redis: {e}")

    # 9. Log Diagnostic output
    q_set_hash = compute_question_set_hash(gen_quiz.get("questions", []))
    log_quiz_diagnostic(
        user_id=user_id,
        module_key=module_key,
        video_id=clean_vid,
        video_title=eff_title,
        transcript_char_count=transcript_char_count,
        transcript_hash=transcript_hash,
        transcript_preview=transcript_text[:300],
        model_name=model_name,
        prompt_version=prompt_version,
        cache_key=cache_key,
        from_cache=False,
        db_record_id=db_quiz.id,
        question_count=len(gen_quiz.get("questions", [])),
        question_set_hash=q_set_hash
    )

    return gen_quiz


@router.get("/generate")
async def generate_quiz(
    topic: str,
    module: str = "intro",
    difficulty: Optional[str] = None,
    video_id: Optional[str] = None,
    video_title: Optional[str] = None,
    force: bool = False,
    user: models.User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Generates video-specific quiz questions grounded in the video's actual YouTube transcript.
    Respects adaptive difficulty set by RL.
    """
    res = await db.execute(select(models.UserState).filter(models.UserState.user_id == user.id))
    user_state = res.scalars().first()
    if not user_state:
        raise HTTPException(status_code=404, detail="User state not found")

    is_dsa_topic = topic in ("Data Structures & Algorithms", "DSA")
    eff_module = DSA_MODULE_ALIASES.get(module, module) if is_dsa_topic else module

    # Difficulty is selected server-side by the existing trained DQN and this
    # user's own recent quiz history; callers cannot override the RL action.
    chosen_difficulty = await _get_rl_selected_difficulty(db, user, user_state, topic)

    if not video_id:
        raise HTTPException(status_code=400, detail="A selected YouTube video_id is required to generate a quiz.")

    target_vid_id = video_id
    target_vid_title = video_title or ""
    quiz_res = await get_or_generate_video_quiz_flow(
        video_id=target_vid_id,
        video_title=target_vid_title,
        topic=topic,
        module_key=eff_module,
        difficulty=chosen_difficulty,
        db=db,
        user_id=user.id,
        question_count=15,
        force_regenerate=force
    )

    quiz_id = str(uuid.uuid4())
    stored_payload = {
        "quiz_id": quiz_id,
        "user_id": user.id,
        "video_id": extract_video_id(target_vid_id),
        "video_title": quiz_res.get("video_title", target_vid_title),
        "topic": topic,
        "module": eff_module,
        "difficulty": chosen_difficulty,
        "cache_key": quiz_res.get("cache_key"),
        "transcript_hash": quiz_res.get("transcript_hash"),
        "questions": quiz_res.get("_internal_questions", [])
    }
    await redis_client.set(f"quiz:{quiz_id}", json.dumps(stored_payload), ex=3600)

    return {
        "quiz_id": quiz_id,
        "video_id": extract_video_id(target_vid_id),
        "video_title": quiz_res.get("video_title", target_vid_title),
        "topic": topic,
        "module": eff_module,
        "difficulty": chosen_difficulty,
        "total_questions": len(quiz_res["questions"]),
        "questions": quiz_res["questions"],
        "from_cache": quiz_res.get("from_cache", False),
        "cache_key": quiz_res.get("cache_key"),
        "transcript_hash": quiz_res.get("transcript_hash")
    }


# ── Video-Specific Endpoints (Section 13) ──

class VideoQuizGenPayload(BaseModel):
    module_key: Optional[str] = "intro"
    difficulty: Optional[str] = None
    question_count: Optional[int] = 15
    topic: Optional[str] = "Machine Learning"
    video_title: Optional[str] = ""


@video_router.post("/{video_id}/generate-quiz")
@router.post("/video/{video_id}/generate")
@router.post("/videos/{video_id}/generate-quiz")
@router.post("/{video_id}/generate-quiz")
async def generate_video_quiz_endpoint(
    video_id: str,
    payload: Optional[VideoQuizGenPayload] = None,
    user: models.User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    POST /videos/{video_id}/generate-quiz
    Generates an intelligent quiz grounded in this exact video's transcript.
    """
    req = payload or VideoQuizGenPayload()
    res = await db.execute(select(models.UserState).filter(models.UserState.user_id == user.id))
    user_state = res.scalars().first()

    if not user_state:
        raise HTTPException(status_code=404, detail="User state not found")
    eff_diff = await _get_rl_selected_difficulty(db, user, user_state, req.topic or "Machine Learning")

    quiz_res = await get_or_generate_video_quiz_flow(
        video_id=video_id,
        video_title=req.video_title or "",
        topic=req.topic or "Machine Learning",
        module_key=req.module_key or "intro",
        difficulty=eff_diff,
        db=db,
        user_id=user.id,
        question_count=req.question_count or 15
    )

    quiz_id = str(uuid.uuid4())
    stored_payload = {
        "quiz_id": quiz_id,
        "user_id": user.id,
        "video_id": extract_video_id(video_id),
        "video_title": quiz_res.get("video_title", req.video_title),
        "topic": req.topic or "Machine Learning",
        "module": req.module_key or "intro",
        "difficulty": eff_diff,
        "cache_key": quiz_res.get("cache_key"),
        "transcript_hash": quiz_res.get("transcript_hash"),
        "questions": quiz_res.get("_internal_questions", quiz_res.get("questions", []))
    }
    await redis_client.set(f"quiz:{quiz_id}", json.dumps(stored_payload), ex=3600)

    return {
        "quiz_id": quiz_id,
        "video_id": extract_video_id(video_id),
        "video_title": quiz_res.get("video_title", req.video_title),
        "difficulty": eff_diff,
        "total_questions": len(quiz_res["questions"]),
        "questions": quiz_res["questions"],
        "from_cache": quiz_res.get("from_cache", False),
        "cache_key": quiz_res.get("cache_key"),
        "transcript_hash": quiz_res.get("transcript_hash")
    }


@video_router.get("/{video_id}/quiz")
@router.get("/video/{video_id}")
@router.get("/videos/{video_id}/quiz")
@router.get("/{video_id}/quiz")
async def get_video_quiz_endpoint(
    video_id: str,
    difficulty: Optional[str] = None,
    module: Optional[str] = "intro",
    topic: Optional[str] = "Machine Learning",
    user: models.User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    GET /videos/{video_id}/quiz
    Returns the valid video-specific quiz for this video ID.
    """
    res = await db.execute(select(models.UserState).filter(models.UserState.user_id == user.id))
    user_state = res.scalars().first()
    if not user_state:
        raise HTTPException(status_code=404, detail="User state not found")
    eff_diff = await _get_rl_selected_difficulty(db, user, user_state, topic or "Machine Learning")

    quiz_res = await get_or_generate_video_quiz_flow(
        video_id=video_id,
        video_title="",
        topic=topic or "Machine Learning",
        module_key=module or "intro",
        difficulty=eff_diff,
        db=db,
        user_id=user.id,
        question_count=15
    )

    quiz_id = str(uuid.uuid4())
    stored_payload = {
        "quiz_id": quiz_id,
        "user_id": user.id,
        "video_id": extract_video_id(video_id),
        "video_title": quiz_res.get("video_title", ""),
        "topic": topic,
        "module": module,
        "difficulty": eff_diff,
        "cache_key": quiz_res.get("cache_key"),
        "transcript_hash": quiz_res.get("transcript_hash"),
        "questions": quiz_res.get("_internal_questions", quiz_res.get("questions", []))
    }
    await redis_client.set(f"quiz:{quiz_id}", json.dumps(stored_payload), ex=3600)

    return {
        "quiz_id": quiz_id,
        "video_id": extract_video_id(video_id),
        "video_title": quiz_res.get("video_title", ""),
        "difficulty": eff_diff,
        "total_questions": len(quiz_res["questions"]),
        "questions": quiz_res["questions"],
        "from_cache": quiz_res.get("from_cache", False),
        "cache_key": quiz_res.get("cache_key"),
        "transcript_hash": quiz_res.get("transcript_hash")
    }


@video_router.post("/{video_id}/regenerate-quiz")
@router.post("/video/{video_id}/regenerate")
@router.post("/videos/{video_id}/regenerate-quiz")
@router.post("/{video_id}/regenerate-quiz")
async def regenerate_video_quiz_endpoint(
    video_id: str,
    payload: Optional[VideoQuizGenPayload] = None,
    user: models.User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    POST /videos/{video_id}/regenerate-quiz
    Forces transcript re-evaluation and regenerates a fresh quiz.
    """
    req = payload or VideoQuizGenPayload()
    res = await db.execute(select(models.UserState).filter(models.UserState.user_id == user.id))
    user_state = res.scalars().first()
    if not user_state:
        raise HTTPException(status_code=404, detail="User state not found")
    eff_diff = await _get_rl_selected_difficulty(db, user, user_state, req.topic or "Machine Learning")

    quiz_res = await get_or_generate_video_quiz_flow(
        video_id=video_id,
        video_title=req.video_title or "",
        topic=req.topic or "Machine Learning",
        module_key=req.module_key or "intro",
        difficulty=eff_diff,
        db=db,
        user_id=user.id,
        question_count=req.question_count or 15,
        force_regenerate=True
    )

    quiz_id = str(uuid.uuid4())
    stored_payload = {
        "quiz_id": quiz_id,
        "user_id": user.id,
        "video_id": extract_video_id(video_id),
        "video_title": quiz_res.get("video_title", req.video_title),
        "topic": req.topic or "Machine Learning",
        "module": req.module_key or "intro",
        "difficulty": eff_diff,
        "cache_key": quiz_res.get("cache_key"),
        "transcript_hash": quiz_res.get("transcript_hash"),
        "questions": quiz_res.get("_internal_questions", quiz_res.get("questions", []))
    }
    await redis_client.set(f"quiz:{quiz_id}", json.dumps(stored_payload), ex=3600)

    return {
        "quiz_id": quiz_id,
        "video_id": extract_video_id(video_id),
        "video_title": quiz_res.get("video_title", req.video_title),
        "difficulty": eff_diff,
        "total_questions": len(quiz_res["questions"]),
        "questions": quiz_res["questions"],
        "regenerated": True,
        "cache_key": quiz_res.get("cache_key"),
        "transcript_hash": quiz_res.get("transcript_hash")
    }


class QuizSubmitPayload(BaseModel):
    quiz_id: str
    topic: str
    module: str
    video_id: Optional[str] = None
    video_title: Optional[str] = None
    response_time_seconds: Optional[float] = None
    answers: Dict[str, str] # { "0": "User Chosen Answer", ... }

@router.post("/submit")
async def submit_quiz(
    payload: QuizSubmitPayload,
    user: models.User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Evaluates submitted quiz, generates itemized answer review, saves detailed history,
    and updates adaptive difficulty for both quizzes and videos.
    """
    quiz_raw = await redis_client.get(f"quiz:{payload.quiz_id}")
    if not quiz_raw:
        # Check if already submitted and saved in DB
        hist_res = await db.execute(
            select(models.QuizHistory).filter(
                models.QuizHistory.quiz_id == payload.quiz_id,
                models.QuizHistory.user_id == user.id
            )
        )
        existing_hist = hist_res.scalars().first()
        if existing_hist:
            return {
                "quiz_id": payload.quiz_id,
                "already_submitted": True,
                "score": existing_hist.score,
                "total_questions": existing_hist.total_questions,
                "percentage": existing_hist.percentage,
                "video_id": existing_hist.video_id,
                "transcript_hash": existing_hist.transcript_hash,
                "questions": existing_hist.questions
            }
        raise HTTPException(status_code=400, detail="Quiz session expired or not found. Please restart quiz.")

    quiz_data = json.loads(quiz_raw)
    if quiz_data.get("user_id") != user.id:
        raise HTTPException(status_code=404, detail="Quiz session not found.")
    if payload.video_id and payload.video_id != quiz_data.get("video_id"):
        raise HTTPException(status_code=400, detail="Submitted video does not match the quiz session.")
    questions = quiz_data["questions"]
    total = len(questions)
    if total != 15:
        raise HTTPException(status_code=400, detail="Quiz session is incomplete or invalid.")

    score = 0
    incorrect_count = 0
    unanswered_count = 0
    detailed_questions = []
    correct_answers_dict = {}

    for idx, q in enumerate(questions):
        idx_str = str(idx)
        raw_ans = str(payload.answers.get(idx_str, payload.answers.get(idx, "")) or "").strip()
        correct_ans = q["correctAnswer"].strip()
        correct_answers_dict[idx_str] = correct_ans

        is_unanswered = (raw_ans == "__UNANSWERED__" or not raw_ans or raw_ans == "No Answer Selected" or raw_ans.lower() == "none")
        if is_unanswered:
            unanswered_count += 1
            is_correct = False
            user_display_ans = "Not answered"
        else:
            is_correct = (raw_ans.lower() == correct_ans.lower())
            if is_correct:
                score += 1
            else:
                incorrect_count += 1
            user_display_ans = raw_ans

        detailed_questions.append({
            "id": idx,
            "question": q["question"],
            "userAnswer": user_display_ans,
            "correctAnswer": correct_ans,
            "isCorrect": is_correct,
            "isUnanswered": is_unanswered,
            "difficulty": q.get("difficulty", quiz_data["difficulty"]),
            "explanation": q.get("explanation", f"Correct answer is {correct_ans}.")
        })

    percentage = round((score / total * 100), 1) if total > 0 else 0.0
    correct_count = score

    # Performance Level Assessment
    if percentage >= 85:
        performance_level = "Exceptional"
    elif percentage >= 70:
        performance_level = "Strong"
    elif percentage >= 50:
        performance_level = "Satisfactory"
    else:
        performance_level = "Needs Improvement"

    # Fetch UserState for adaptation and progress
    res = await db.execute(select(models.UserState).filter(models.UserState.user_id == user.id))
    user_state = res.scalars().first()
    if not user_state:
        user_state = models.UserState(user_id=user.id)
        db.add(user_state)

    # ── Adaptive Engine ──
    # Adjust video and quiz difficulty based on performance
    topic = payload.topic
    ability_map = dict(user_state.topic_ability or {})
    topic_ability = dict(ability_map.get(topic, {}))
    current_level = topic_ability.get("videoLevel", user_state.current_difficulty or "beginner")

    if percentage >= 85:
        if current_level == "beginner":
            next_diff = "intermediate"
        elif current_level == "intermediate":
            next_diff = "advanced"
        else:
            next_diff = "advanced"
        next_quiz_level = "hard"
        feedback = f"Outstanding performance ({percentage}%)! Difficulty advanced to {next_diff.capitalize()} for more challenging material."
    elif percentage >= 70:
        next_diff = current_level
        next_quiz_level = "medium" if current_level != "advanced" else "hard"
        feedback = f"Good grasp of concepts ({percentage}%). Maintaining {current_level.capitalize()} level to reinforce mastery."
    elif percentage >= 50:
        next_diff = current_level
        next_quiz_level = "medium"
        feedback = f"Passing score ({percentage}%). Further review recommended before advancing."
    else:
        if current_level == "advanced":
            next_diff = "intermediate"
        else:
            next_diff = "beginner"
        next_quiz_level = "easy"
        feedback = f"Score ({percentage}%). Course video recommendations adjusted to {next_diff.capitalize()} to build core fundamentals."

    attempts = topic_ability.get("attempts", 0) + 1
    prev_avg = topic_ability.get("quizAverage", percentage)
    new_avg = round((prev_avg * (attempts - 1) + percentage) / attempts, 1)

    topic_ability.update({
        "abilityLevel": next_diff.capitalize(),
        "videoLevel": next_diff,
        "quizLevel": next_quiz_level,
        "quizAverage": new_avg,
        "lastScore": percentage,
        "attempts": attempts,
        "updatedAt": datetime.utcnow().isoformat()
    })
    ability_map[topic] = topic_ability
    user_state.topic_ability = ability_map
    user_state.current_difficulty = next_diff

    # Update Module Progress
    is_dsa_topic = topic in ("Data Structures & Algorithms", "DSA")
    eff_mod_keys = DSA_MODULE_KEYS if is_dsa_topic else MODULE_KEYS
    eff_module = DSA_MODULE_ALIASES.get(payload.module, payload.module) if is_dsa_topic else payload.module

    now_iso = datetime.utcnow().isoformat()
    progress = dict(user_state.module_progress or {})
    default_mod_dict = {m: ("active" if idx == 0 else "locked") for idx, m in enumerate(eff_mod_keys)}
    topic_prog = dict(progress.get(topic, default_mod_dict))
    for m in eff_mod_keys:
        topic_prog.setdefault(m, "locked")

    module_passed = percentage >= 60
    if module_passed:
        topic_prog[eff_module] = "completed"
        # Unlock next module
        if eff_module in eff_mod_keys:
            curr_idx = eff_mod_keys.index(eff_module)
            if curr_idx + 1 < len(eff_mod_keys):
                next_mod = eff_mod_keys[curr_idx + 1]
                if topic_prog.get(next_mod) != "completed":
                    topic_prog[next_mod] = "active"
                    user_state.current_module = next_mod
        progress[topic] = topic_prog
        user_state.module_progress = progress

    # Streak & Active Learning Day
    today_str = datetime.utcnow().strftime("%Y-%m-%d")
    record_active_learning_day(user_state, today_str)

    # Persist in QuizHistory
    eff_video_id = payload.video_id or quiz_data.get("video_id")
    eff_video_title = payload.video_title or quiz_data.get("video_title")

    history_entry = models.QuizHistory(
        user_id=user.id,
        topic=topic,
        module_key=eff_module,
        video_id=eff_video_id,
        video_title=eff_video_title,
        transcript_hash=quiz_data.get("transcript_hash"),
        difficulty=quiz_data["difficulty"],
        quiz_score=percentage,
        code_score=100.0 if module_passed else 50.0,
        reward=percentage / 100.0,
        quiz_id=payload.quiz_id,
        questions=detailed_questions,
        user_answers=payload.answers,
        correct_answers=correct_answers_dict,
        score=correct_count,
        total_questions=total,
        percentage=percentage,
        unanswered=unanswered_count,
        completed_at=now_iso,
        response_time_seconds=(
            max(0.0, min(float(payload.response_time_seconds), total * 30.0))
            if payload.response_time_seconds is not None else None
        )
    )
    db.add(history_entry)

    # Research cohort initial performance category (immutable baseline)
    if not getattr(user_state, "initial_performance_category", None):
        if percentage >= 75:
            user_state.initial_performance_category = "excellent"
        elif percentage >= 50:
            user_state.initial_performance_category = "average"
        else:
            user_state.initial_performance_category = "below_average"

    # Dynamic current ability adaptation (EMA)
    prev_ability = getattr(user_state, "current_ability", 0.5) or 0.5
    user_state.current_ability = round(0.7 * float(prev_ability) + 0.3 * (percentage / 100.0), 3)

    # Invalidate dashboard insights and learning caches in Redis for instant synchronization
    try:
        await redis_client.delete(f"dashboard_insights:{user.id}")
        await redis_client.delete(f"learning_resume:{user.id}")
        await redis_client.delete(f"dashboard_summary:{user.id}")
    except Exception as e:
        logging.warning(f"Error invalidating cache: {e}")

    # Activity Log
    act = models.LearningActivity(
        user_id=user.id,
        activity_type="completed_quiz",
        title=f"Completed {topic} ({payload.module.capitalize()}) Quiz",
        description=f"Scored {score}/{total} ({percentage}%) - {performance_level}",
        topic=topic,
        created_at=now_iso
    )
    db.add(act)

    await db.commit()

    return {
        "success": True,
        "quiz_id": payload.quiz_id,
        "video_id": eff_video_id,
        "video_title": eff_video_title,
        "transcript_hash": quiz_data.get("transcript_hash"),
        "topic": topic,
        "module": payload.module,
        "difficulty": quiz_data["difficulty"],
        "score": score,
        "total_questions": total,
        "percentage": percentage,
        "response_time_seconds": history_entry.response_time_seconds,
        "correct_count": correct_count,
        "incorrect_count": incorrect_count,
        "unanswered_count": unanswered_count,
        "performance_level": performance_level,
        "adaptive_feedback": feedback,
        "next_difficulty": next_diff,
        "module_passed": module_passed,
        "questions": detailed_questions,
        "completed_at": now_iso
    }

@router.get("/{quiz_id}/results")
async def get_quiz_results(
    quiz_id: str,
    user: models.User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Retrieves stored quiz results by quiz_id."""
    res = await db.execute(
        select(models.QuizHistory)
        .filter(models.QuizHistory.quiz_id == quiz_id, models.QuizHistory.user_id == user.id)
    )
    hist = res.scalars().first()
    if not hist:
        raise HTTPException(status_code=404, detail="Quiz result not found")

    questions_list = hist.questions or []
    tot = hist.total_questions or len(questions_list) or 15
    corr = hist.score or sum(1 for q in questions_list if q.get("isCorrect"))
    unans = sum(1 for q in questions_list if q.get("isUnanswered"))
    incorr = max(0, tot - corr - unans)

    return {
        "quiz_id": hist.quiz_id,
        "video_id": hist.video_id,
        "video_title": hist.video_title,
        "transcript_hash": hist.transcript_hash,
        "topic": hist.topic,
        "module": hist.module_key,
        "difficulty": hist.difficulty,
        "score": corr,
        "total_questions": tot,
        "percentage": hist.percentage or hist.quiz_score or round(corr / tot * 100, 1),
        "response_time_seconds": hist.response_time_seconds,
        "correct_count": corr,
        "incorrect_count": incorr,
        "unanswered_count": unans,
        "questions": questions_list,
        "completed_at": hist.completed_at
    }

@router.get("/history")
async def get_quiz_history(
    user: models.User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Returns past quiz attempts for the user."""
    res = await db.execute(
        select(models.QuizHistory)
        .filter(models.QuizHistory.user_id == user.id)
        .order_by(models.QuizHistory.id.desc())
        .limit(20)
    )
    history = res.scalars().all()
    return {
        "history": [
            {
                "id": h.id,
                "quiz_id": h.quiz_id,
                "topic": h.topic,
                "module": h.module_key,
                "video_id": h.video_id,
                "transcript_hash": h.transcript_hash,
                "difficulty": h.difficulty,
                "score": h.score,
                "total_questions": h.total_questions,
                "percentage": h.percentage or h.quiz_score,
                "response_time_seconds": h.response_time_seconds,
                "completed_at": h.completed_at
            }
            for h in history
        ]
    }
