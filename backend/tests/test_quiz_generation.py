"""
test_quiz_generation.py
-----------------------
Unit tests for quiz_generation_service:
- Strict question validation (4 options, uniqueness, 1 correct answer, excerpt match)
- Filtering invalid/unsupported questions
- Client formatting (hiding answers, converting options to list)
- Timestamp validation
"""

import unittest
from unittest.mock import MagicMock, patch

from services.quiz_generation_service import (
    validate_question,
    validate_and_filter_quiz,
    format_quiz_for_client,
    generate_video_quiz,
    QuestionValidationError
)


class TestQuizGenerationService(unittest.TestCase):

    def setUp(self):
        self.sample_transcript = (
            "Supervised learning is an approach to creating artificial intelligence where the program is trained on pre-labeled data. "
            "Linear regression is used for predicting continuous numerical values like house prices. "
            "Classification algorithms predict discrete categorical labels like spam or not spam."
        )

    def test_validate_question_success(self):
        valid_q = {
            "question_id": "q1",
            "question": "What is the primary objective of linear regression?",
            "options": [
                {"value": "A", "label": "Predict continuous numerical values"},
                {"value": "B", "label": "Sort unsupervised clusters"},
                {"value": "C", "label": "Generate synthetic images"},
                {"value": "D", "label": "Compress image pixels"}
            ],
            "correct_answer": "A",
            "explanation": "Linear regression is used for predicting continuous numerical values as stated in the video.",
            "difficulty": "beginner",
            "transcript_timestamp": 25.0,
            "supporting_transcript_excerpt": "Linear regression is used for predicting continuous numerical values like house prices."
        }

        is_valid, reason = validate_question(valid_q, self.sample_transcript.lower(), video_duration=120.0)
        self.assertTrue(is_valid, f"Expected valid question, failed with: {reason}")
        self.assertIsNone(reason)

    def test_validate_question_fewer_than_four_options_fails(self):
        invalid_q = {
            "question_id": "q2",
            "question": "What is supervised learning?",
            "options": [
                {"value": "A", "label": "Trained on pre-labeled data"},
                {"value": "B", "label": "Learning without any labels"}
            ],
            "correct_answer": "A",
            "explanation": "Supervised learning uses pre-labeled data.",
            "difficulty": "beginner",
            "supporting_transcript_excerpt": "trained on pre-labeled data"
        }
        is_valid, reason = validate_question(invalid_q, self.sample_transcript.lower())
        self.assertFalse(is_valid)
        self.assertIn("must have exactly 4 options", reason)

    def test_validate_question_duplicate_options_fails(self):
        invalid_q = {
            "question_id": "q3",
            "question": "What is classification?",
            "options": [
                {"value": "A", "label": "Predict discrete labels"},
                {"value": "B", "label": "Predict discrete labels"}, # Duplicate label
                {"value": "C", "label": "Predict continuous values"},
                {"value": "D", "label": "Cluster unlabeled samples"}
            ],
            "correct_answer": "A",
            "explanation": "Classification predicts discrete labels.",
            "difficulty": "beginner",
            "supporting_transcript_excerpt": "Classification algorithms predict discrete categorical labels"
        }
        is_valid, reason = validate_question(invalid_q, self.sample_transcript.lower())
        self.assertFalse(is_valid)
        self.assertIn("option labels must be unique", reason)

    def test_validate_question_untraceable_excerpt_fails(self):
        invalid_q = {
            "question_id": "q4",
            "question": "How do quantum computers work?",
            "options": [
                {"value": "A", "label": "Qubits and superposition"},
                {"value": "B", "label": "Silicon microtransistors"},
                {"value": "C", "label": "Pneumatic logic gates"},
                {"value": "D", "label": "Vacuum thermionic valves"}
            ],
            "correct_answer": "A",
            "explanation": "Quantum computing uses superposition.",
            "difficulty": "advanced",
            "supporting_transcript_excerpt": "Quantum entanglement and qubits operate at subatomic cryo temperatures."
        }
        # Excerpt is about quantum mechanics, transcript is about supervised learning
        is_valid, reason = validate_question(invalid_q, self.sample_transcript.lower())
        self.assertFalse(is_valid)
        self.assertIn("not traceable to the supplied transcript", reason)

    def test_validate_and_filter_quiz_deduplication(self):
        raw_quiz = {
            "questions": [
                {
                    "question_id": "q1",
                    "question": "What does linear regression predict?",
                    "options": [
                        {"value": "A", "label": "Continuous numerical values"},
                        {"value": "B", "label": "Categorical binary labels"},
                        {"value": "C", "label": "Audio signals"},
                        {"value": "D", "label": "Unsupervised groupings"}
                    ],
                    "correct_answer": "A",
                    "explanation": "Predicts continuous numbers.",
                    "difficulty": "beginner",
                    "supporting_transcript_excerpt": "Linear regression is used for predicting continuous numerical values"
                },
                {
                    "question_id": "q2",
                    "question": "What does linear regression predict?", # Duplicate stem
                    "options": [
                        {"value": "A", "label": "Continuous values"},
                        {"value": "B", "label": "Categorical values"},
                        {"value": "C", "label": "Audio"},
                        {"value": "D", "label": "None"}
                    ],
                    "correct_answer": "A",
                    "explanation": "Predicts continuous values.",
                    "difficulty": "beginner",
                    "supporting_transcript_excerpt": "Linear regression is used for predicting continuous numerical values"
                }
            ]
        }
        filtered = validate_and_filter_quiz(raw_quiz, self.sample_transcript)
        # Second question should be filtered out as duplicate
        self.assertEqual(len(filtered["questions"]), 1)

    def test_format_quiz_for_client_hides_answers(self):
        quiz_payload = {
            "video_id": "i_LwzRVP7bg",
            "video_title": "Machine Learning for Everybody",
            "difficulty": "beginner",
            "questions": [
                {
                    "question_id": "q1",
                    "question": "What is linear regression?",
                    "options": [
                        {"value": "A", "label": "Option Alpha"},
                        {"value": "B", "label": "Option Beta"},
                        {"value": "C", "label": "Option Gamma"},
                        {"value": "D", "label": "Option Delta"}
                    ],
                    "correct_answer": "B",
                    "explanation": "Option Beta is correct based on definitions.",
                    "difficulty": "beginner",
                    "transcript_timestamp": 45.0,
                    "supporting_transcript_excerpt": "Option Beta definition."
                }
            ]
        }

        formatted = format_quiz_for_client(quiz_payload)
        client_q = formatted["questions"][0]
        # Verify client questions do NOT expose correctAnswer or correct_value
        self.assertNotIn("correctAnswer", client_q)
        self.assertNotIn("correct_value", client_q)
        self.assertEqual(client_q["options"], ["Option Alpha", "Option Beta", "Option Gamma", "Option Delta"])
        self.assertEqual(client_q["transcript_timestamp"], 45.0)

        # Internal questions for Redis session DO contain correctAnswer
        internal_q = formatted["_internal_questions"][0]
        self.assertEqual(internal_q["correctAnswer"], "Option Beta")

    @patch("services.quiz_generation_service._save_debug_prompt")
    @patch("services.quiz_generation_service.transcript_service.chunk_transcript", return_value=[])
    @patch(
        "services.quiz_generation_service.openai_service.generate_structured_quiz",
        return_value={"data": {"questions": []}}
    )
    def test_incomplete_llm_response_retries_then_fails_without_fallback(
        self, mock_generate, _mock_chunks, _mock_debug
    ):
        transcript_data = {
            "transcript": self.sample_transcript,
            "segments": [],
            "transcript_hash": "0" * 64
        }
        with self.assertRaises(QuestionValidationError):
            generate_video_quiz(
                video_id="i_LwzRVP7bg",
                video_title="Transcript quiz test",
                module_key="intro",
                transcript_data=transcript_data,
                difficulty="intermediate",
                question_count=15,
                topic="Machine Learning"
            )
        self.assertEqual(mock_generate.call_count, 2)
        self.assertIn("Learner Difficulty: intermediate", mock_generate.call_args.kwargs["prompt"])


if __name__ == "__main__":
    unittest.main()
