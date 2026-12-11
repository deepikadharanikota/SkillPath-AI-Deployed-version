"""
transcript_service.py
---------------------
High-reliability YouTube transcript extraction, cleaning, timestamp preservation,
semantic sectioning, SHA-256 hashing, and local caching for SkillPath AI.
"""

import os
import re
import json
import hashlib
import logging
from typing import Dict, List, Any, Optional, Tuple
from pathlib import Path

from youtube_transcript_api import YouTubeTranscriptApi

logger = logging.getLogger("skillpath.transcript_service")
logger.setLevel(logging.INFO)

TRANSCRIPT_CACHE_DIR = Path(__file__).resolve().parent.parent / "qgen" / "_cache" / "transcripts"
TRANSCRIPT_CACHE_DIR.mkdir(parents=True, exist_ok=True)

YOUTUBE_ID_PATTERN = re.compile(
    r'(?:youtube\.com\/(?:[^\/\n\s]+\/\S+\/|(?:v|e(?:mbed)?)\/|\S*?[?&]v=)|youtu\.be\/)([a-zA-Z0-9_-]{11})'
)
RAW_ID_PATTERN = re.compile(r'^[a-zA-Z0-9_-]{11}$')

NOISE_PATTERN = re.compile(r'\[(Music|Applause|Laughter|Cheering|Silence|Sound)\]|\((Music|Applause|Laughter)\)', re.IGNORECASE)


class TranscriptUnavailableError(Exception):
    """Raised when a video transcript cannot be retrieved via YouTube or Whisper."""
    pass


def extract_video_id(url_or_id: str) -> str:
    """Extract 11-character YouTube video ID from a URL or raw ID."""
    if not url_or_id:
        raise ValueError("Video identifier cannot be empty.")
    
    clean_val = url_or_id.strip()
    if RAW_ID_PATTERN.match(clean_val):
        return clean_val

    match = YOUTUBE_ID_PATTERN.search(clean_val)
    if match:
        return match.group(1)

    # Fallback to simple split
    if "v=" in clean_val:
        return clean_val.split("v=")[1].split("&")[0][:11]
    if "youtu.be/" in clean_val:
        return clean_val.split("youtu.be/")[1].split("?")[0][:11]

    raise ValueError(f"Could not extract a valid 11-character YouTube video ID from: '{url_or_id}'")


def clean_caption_text(raw_text: str) -> str:
    """Clean caption noise while preserving technical terms, code, and punctuation."""
    if not raw_text:
        return ""
    # Remove caption sound tags like [Music] or (Applause)
    cleaned = NOISE_PATTERN.sub(" ", raw_text)
    # Decode common HTML entities
    cleaned = cleaned.replace("&amp;", "&").replace("&#39;", "'").replace("&quot;", '"').replace("&lt;", "<").replace("&gt;", ">")
    # Normalize excessive spaces and linebreaks
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    return cleaned


def deduplicate_consecutive_fragments(segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Remove rolling duplicate text fragments common in auto-generated YouTube subtitles.
    Preserves start and end timestamps.
    """
    if not segments:
        return []

    cleaned_segments: List[Dict[str, Any]] = []
    prev_text = ""

    for seg in segments:
        text = clean_caption_text(seg.get("text", ""))
        if not text:
            continue

        # Check for consecutive identical lines
        if text.lower() == prev_text.lower():
            continue

        # Check if current text is just a prefix of previous or vice versa
        if prev_text and (text.lower().startswith(prev_text.lower()) or prev_text.lower().endswith(text.lower())):
            # If current text is longer, update previous segment text and end time
            if len(text) > len(prev_text) and cleaned_segments:
                cleaned_segments[-1]["text"] = text
                cleaned_segments[-1]["end"] = max(cleaned_segments[-1]["end"], seg.get("end", seg.get("start", 0) + 1.0))
                prev_text = text
                continue
            else:
                continue

        cleaned_segments.append({
            "start": round(float(seg.get("start", 0.0)), 2),
            "end": round(float(seg.get("end", seg.get("start", 0.0) + seg.get("duration", 2.0))), 2),
            "text": text
        })
        prev_text = text

    return cleaned_segments


def compute_transcript_hash(transcript_text: str) -> str:
    """Compute SHA-256 hash of cleaned transcript text."""
    normalized = re.sub(r'\s+', ' ', transcript_text.strip().lower())
    return hashlib.sha256(normalized.encode('utf-8')).hexdigest()


class TranscriptService:
    """Service for extracting, processing, and chunking YouTube transcripts."""

    def __init__(self, cache_dir: Optional[Path] = None):
        self.cache_dir = cache_dir or TRANSCRIPT_CACHE_DIR
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _get_cache_path(self, video_id: str) -> Path:
        return self.cache_dir / f"{video_id}.json"

    def get_cached_transcript(self, video_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve cached transcript from disk if available."""
        cache_file = self._get_cache_path(video_id)
        if cache_file.is_file():
            try:
                with open(cache_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if data.get("status") == "success" and data.get("transcript"):
                        data["video_id"] = video_id
                        data["transcript_hash"] = compute_transcript_hash(data["transcript"])
                        return data
            except Exception as e:
                logger.warning(f"Error reading transcript cache for {video_id}: {e}")
        return None

    def save_cached_transcript(self, video_id: str, data: Dict[str, Any]):
        """Persist processed transcript data to disk cache."""
        cache_file = self._get_cache_path(video_id)
        try:
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.warning(f"Error saving transcript cache for {video_id}: {e}")

    def fetch_video_transcript(
        self,
        video_id_or_url: str,
        video_title: str = "",
        force_refresh: bool = False
    ) -> Dict[str, Any]:
        """
        Extracts, cleans, and structures transcript for a YouTube video.
        Returns standardized dict with video_id, title, full transcript,
        timestamped segments, transcript_hash, and status.
        """
        video_id = extract_video_id(video_id_or_url)

        # 1. Check disk cache first unless forced
        if not force_refresh:
            cached = self.get_cached_transcript(video_id)
            if cached:
                if video_title and not cached.get("video_title"):
                    cached["video_title"] = video_title
                logger.info(f"[Transcript Cache] Loaded transcript for video {video_id} ({len(cached.get('segments', []))} segments)")
                return cached

        logger.info(f"[Transcript Fetcher] Fetching YouTube captions for video {video_id}...")
        raw_segments = []

        # 2. Extract using YouTubeTranscriptApi
        try:
            api = YouTubeTranscriptApi()
            # Try fetching transcript with language preferences
            try:
                fetched = api.fetch(video_id, languages=['en', 'en-US', 'en-GB', 'en-CA', 'auto'])
            except Exception:
                # Fallback to default fetch if specific language list is rejected
                fetched = api.fetch(video_id)

            for item in fetched:
                txt = getattr(item, "text", "") or (item.get("text") if isinstance(item, dict) else "")
                start = getattr(item, "start", 0.0) or (item.get("start", 0.0) if isinstance(item, dict) else 0.0)
                duration = getattr(item, "duration", 2.0) or (item.get("duration", 2.0) if isinstance(item, dict) else 2.0)
                raw_segments.append({
                    "start": float(start),
                    "end": float(start) + float(duration),
                    "duration": float(duration),
                    "text": str(txt)
                })
        except Exception as yt_err:
            logger.warning(f"YouTube captions fetch error for {video_id}: {yt_err}")
            # Try Whisper fallback if audio file is available
            from services.openai_service import openai_service
            audio_candidate = self.cache_dir / f"{video_id}.mp3"
            if audio_candidate.is_file() and openai_service.has_api_key:
                try:
                    logger.info(f"Attempting Whisper fallback transcription for {video_id}...")
                    whisper_text = openai_service.transcribe_audio_whisper(str(audio_candidate))
                    raw_segments.append({"start": 0.0, "end": 60.0, "text": whisper_text})
                except Exception as wh_err:
                    logger.error(f"Whisper fallback failed for {video_id}: {wh_err}")
            
            if not raw_segments:
                raise TranscriptUnavailableError(
                    f"Unable to extract YouTube transcript for video ID '{video_id}'. "
                    f"Captions are unavailable or disabled by the video owner. "
                    f"Please choose another video or check video accessibility."
                ) from yt_err

        # 3. Clean and deduplicate fragments
        cleaned_segments = deduplicate_consecutive_fragments(raw_segments)
        if not cleaned_segments:
            raise TranscriptUnavailableError(
                f"Transcript for video ID '{video_id}' contains no usable speech or captions after cleaning."
            )

        full_transcript = " ".join(seg["text"] for seg in cleaned_segments)
        transcript_hash = compute_transcript_hash(full_transcript)

        payload = {
            "video_id": video_id,
            "video_title": video_title or f"Video ({video_id})",
            "transcript": full_transcript,
            "segments": cleaned_segments,
            "transcript_hash": transcript_hash,
            "status": "success",
            "total_segments": len(cleaned_segments),
            "estimated_duration_seconds": cleaned_segments[-1]["end"] if cleaned_segments else 0.0
        }

        # 4. Save to cache
        self.save_cached_transcript(video_id, payload)
        logger.info(f"[Transcript Fetcher] Successfully processed transcript for {video_id} ({len(cleaned_segments)} segments, hash={transcript_hash[:10]}...)")
        return payload

    def chunk_transcript(
        self,
        transcript_data: Dict[str, Any],
        target_words_per_chunk: int = 250,
        min_words_per_chunk: int = 80
    ) -> List[Dict[str, Any]]:
        """
        Splits timestamped segments into coherent, chronological chunks.
        Preserves segment start/end timestamps and prevents splitting mid-explanation.
        """
        segments = transcript_data.get("segments", [])
        if not segments:
            full_text = transcript_data.get("transcript", "")
            return [{
                "chunk_index": 0,
                "start": 0.0,
                "end": 0.0,
                "text": full_text,
                "word_count": len(full_text.split())
            }]

        chunks: List[Dict[str, Any]] = []
        current_texts: List[str] = []
        current_words = 0
        chunk_start = segments[0]["start"]
        chunk_end = segments[0]["end"]

        for seg in segments:
            text = seg["text"].strip()
            if not text:
                continue
            words_in_seg = len(text.split())

            if current_texts and (current_words + words_in_seg > target_words_per_chunk):
                chunks.append({
                    "chunk_index": len(chunks),
                    "start": round(chunk_start, 1),
                    "end": round(chunk_end, 1),
                    "text": " ".join(current_texts),
                    "word_count": current_words
                })
                current_texts = []
                current_words = 0
                chunk_start = seg["start"]

            current_texts.append(text)
            current_words += words_in_seg
            chunk_end = seg["end"]

        if current_texts:
            tail_text = " ".join(current_texts)
            if chunks and (current_words < min_words_per_chunk):
                # Merge into last chunk if too short
                chunks[-1]["text"] += " " + tail_text
                chunks[-1]["end"] = round(chunk_end, 1)
                chunks[-1]["word_count"] += current_words
            else:
                chunks.append({
                    "chunk_index": len(chunks),
                    "start": round(chunk_start, 1),
                    "end": round(chunk_end, 1),
                    "text": tail_text,
                    "word_count": current_words
                })

        return chunks


# Singleton instance
transcript_service = TranscriptService()
