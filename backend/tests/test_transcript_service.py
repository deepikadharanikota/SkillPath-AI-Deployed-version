"""
test_transcript_service.py
--------------------------
Unit tests for TranscriptService:
- URL parsing & Video ID extraction
- Caption cleaning & consecutive duplicate removal
- SHA-256 hash deterministic calculation
- Timestamped semantic chunking
- Transcript caching to disk
- Exception handling for unavailable transcripts
"""

import unittest
import tempfile
import shutil
from pathlib import Path
from unittest.mock import MagicMock, patch

from services.transcript_service import (
    TranscriptService,
    extract_video_id,
    clean_caption_text,
    deduplicate_consecutive_fragments,
    compute_transcript_hash,
    TranscriptUnavailableError
)


class TestTranscriptService(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.service = TranscriptService(cache_dir=Path(self.temp_dir))

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_extract_video_id_variants(self):
        # Full youtube.com/watch?v=
        self.assertEqual(extract_video_id("https://www.youtube.com/watch?v=i_LwzRVP7bg"), "i_LwzRVP7bg")
        # With extra parameters
        self.assertEqual(extract_video_id("https://www.youtube.com/watch?v=KNAWp2S3w94&t=120s&ab_channel=Google"), "KNAWp2S3w94")
        # youtu.be short url
        self.assertEqual(extract_video_id("https://youtu.be/Gv9_4yMHFhI?t=15"), "Gv9_4yMHFhI")
        # embed url
        self.assertEqual(extract_video_id("https://www.youtube.com/embed/gmvvaobm7eQ"), "gmvvaobm7eQ")
        # raw 11-char ID
        self.assertEqual(extract_video_id("pqNCD_5r0IU"), "pqNCD_5r0IU")

    def test_extract_video_id_invalid(self):
        with self.assertRaises(ValueError):
            extract_video_id("https://example.com/not_a_video")
        with self.assertRaises(ValueError):
            extract_video_id("")

    def test_clean_caption_text(self):
        raw = " [Music] Hello and welcome to Machine Learning &amp; Deep Learning! [Applause]  "
        cleaned = clean_caption_text(raw)
        self.assertEqual(cleaned, "Hello and welcome to Machine Learning & Deep Learning!")

    def test_deduplicate_consecutive_fragments(self):
        segments = [
            {"start": 0.0, "end": 2.0, "text": "Welcome to machine learning"},
            {"start": 1.5, "end": 4.0, "text": "Welcome to machine learning in Python"},  # Prefix overlap
            {"start": 4.1, "end": 6.0, "text": "Supervised learning models"},
            {"start": 6.1, "end": 8.0, "text": "Supervised learning models"}  # Exact duplicate
        ]
        deduped = deduplicate_consecutive_fragments(segments)
        self.assertEqual(len(deduped), 2)
        self.assertEqual(deduped[0]["text"], "Welcome to machine learning in Python")
        self.assertEqual(deduped[1]["text"], "Supervised learning models")

    def test_compute_transcript_hash(self):
        t1 = "Machine learning is the study of algorithms."
        t2 = "  Machine   learning is the STUDY of algorithms.  "
        # Hashes should be identical after whitespace & case normalization
        self.assertEqual(compute_transcript_hash(t1), compute_transcript_hash(t2))
        self.assertEqual(len(compute_transcript_hash(t1)), 64)

    def test_chunk_transcript_timestamps(self):
        segments = [
            {"start": 0.0, "end": 10.0, "text": "Section 1 explains supervised learning algorithms in depth."},
            {"start": 10.5, "end": 20.0, "text": "Section 2 focuses on linear regression and cost functions."},
            {"start": 20.5, "end": 30.0, "text": "Section 3 discusses gradient descent and convergence."}
        ]
        transcript_data = {
            "transcript": "Full text",
            "segments": segments,
            "estimated_duration_seconds": 30.0
        }
        chunks = self.service.chunk_transcript(transcript_data, target_words_per_chunk=10, min_words_per_chunk=5)
        self.assertGreaterEqual(len(chunks), 1)
        self.assertEqual(chunks[0]["start"], 0.0)
        self.assertIn("Section 1", chunks[0]["text"])

    @patch("services.transcript_service.YouTubeTranscriptApi")
    def test_fetch_video_transcript_and_cache(self, mock_yt):
        mock_snippet_1 = MagicMock(text="Introduction to Neural Networks.", start=0.0, duration=5.0)
        mock_snippet_2 = MagicMock(text="Backpropagation algorithm steps.", start=5.0, duration=7.0)
        mock_api = MagicMock()
        mock_api.fetch.return_value = [mock_snippet_1, mock_snippet_2]
        mock_yt.return_value = mock_api

        # 1. First call fetches and writes to cache
        res = self.service.fetch_video_transcript("test_vid_11", video_title="Neural Nets")
        self.assertEqual(res["video_id"], "test_vid_11")
        self.assertEqual(res["status"], "success")
        self.assertEqual(len(res["segments"]), 2)
        self.assertEqual(mock_api.fetch.call_count, 1)

        # 2. Second call should hit the disk cache without calling YouTube API again
        res2 = self.service.fetch_video_transcript("test_vid_11", video_title="Neural Nets")
        self.assertEqual(res2["transcript_hash"], res["transcript_hash"])
        self.assertEqual(mock_api.fetch.call_count, 1)

    @patch("services.transcript_service.YouTubeTranscriptApi")
    def test_fetch_video_transcript_unavailable_raises_clear_error(self, mock_yt):
        mock_api = MagicMock()
        mock_api.fetch.side_effect = Exception("Subtitles disabled")
        mock_yt.return_value = mock_api

        with self.assertRaises(TranscriptUnavailableError) as ctx:
            self.service.fetch_video_transcript("bad_video_1")
        self.assertIn("Unable to extract YouTube transcript", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
