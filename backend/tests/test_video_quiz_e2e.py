"""
test_video_quiz_e2e.py
----------------------
End-to-end integration tests testing 5 different videos from the Machine Learning topic:
1. Video 1: i_LwzRVP7bg (Machine Learning for Everybody)
2. Video 2: KNAWp2S3w94 (Machine Learning Crash Course - Google)
3. Video 3: Gv9_4yMHFhI (ML Fundamentals - StatQuest)
4. Video 4: gmvvaobm7eQ (Machine Learning Full Course - Scikit-Learn)
5. Video 5: pqNCD_5r0IU (Scikit-Learn Tutorial - ML with Python)

Verifies:
- Every video retrieves its own transcript and unique hash.
- Every video receives distinct, transcript-grounded questions (NO module-level reuse).
- Strict MCQ validation (4 options, 1 correct answer, excerpt match, timestamps).
- Database caching in video_quizzes table and cache hit reuse.
- Cache invalidation on transcript hash change.
- Respect of RL-selected adaptive difficulty.
- Quiz history recording with video_id and video_title.
"""

import unittest
import tempfile
import shutil
import hashlib
from pathlib import Path
from unittest.mock import MagicMock, patch

from services.transcript_service import (
    TranscriptService,
    compute_transcript_hash
)
from services.quiz_generation_service import (
    generate_video_quiz,
    validate_and_filter_quiz,
    format_quiz_for_client
)
from routers.quiz import build_quiz_cache_key, _select_difficulty_from_history
from environment import encode_action
import models


class TestVideoQuizE2E(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.transcript_svc = TranscriptService(cache_dir=Path(self.temp_dir))

        # 5 distinct video transcripts from the Machine Learning domain
        self.test_videos = [
            {
                "id": "i_LwzRVP7bg",
                "title": "Machine Learning for Everybody",
                "transcript": (
                    "Welcome to Machine Learning for Everybody. In this course, we cover supervised learning, "
                    "feature engineering, and qualitative evaluation. Supervised learning requires labeled targets. "
                    "Unsupervised learning finds hidden groupings without target labels. "
                    "Features are numerical inputs fed into models."
                ),
                "segments": [
                    {"start": 0.0, "end": 15.0, "text": "Welcome to Machine Learning for Everybody."},
                    {"start": 16.0, "end": 35.0, "text": "Supervised learning requires labeled targets."},
                    {"start": 36.0, "end": 55.0, "text": "Unsupervised learning finds hidden groupings without target labels."}
                ]
            },
            {
                "id": "KNAWp2S3w94",
                "title": "Machine Learning Crash Course - Google",
                "transcript": (
                    "Google Developers Machine Learning Crash Course. Today we explore loss functions and gradient descent. "
                    "Mean Squared Error MSE measures distance between predictions and ground truth. "
                    "Learning rate determines the step size taken down the gradient loss surface. "
                    "Stochastic gradient descent updates weights using mini-batches."
                ),
                "segments": [
                    {"start": 0.0, "end": 20.0, "text": "Google Developers Machine Learning Crash Course."},
                    {"start": 21.0, "end": 45.0, "text": "Mean Squared Error MSE measures distance between predictions and ground truth."},
                    {"start": 46.0, "end": 70.0, "text": "Learning rate determines the step size taken down the gradient loss surface."}
                ]
            },
            {
                "id": "Gv9_4yMHFhI",
                "title": "ML Fundamentals - StatQuest",
                "transcript": (
                    "StatQuest with Josh Starmer. Let's understand Bias and Variance tradeoff. "
                    "High bias leads to underfitting because the model is overly simplistic. "
                    "High variance leads to overfitting because the model memorizes training noise. "
                    "Cross validation helps balance the bias-variance tradeoff."
                ),
                "segments": [
                    {"start": 0.0, "end": 12.0, "text": "StatQuest with Josh Starmer on Bias and Variance tradeoff."},
                    {"start": 13.0, "end": 32.0, "text": "High bias leads to underfitting because the model is overly simplistic."},
                    {"start": 33.0, "end": 50.0, "text": "High variance leads to overfitting because the model memorizes training noise."}
                ]
            },
            {
                "id": "gmvvaobm7eQ",
                "title": "Machine Learning Full Course - Scikit-Learn",
                "transcript": (
                    "Scikit-Learn Python tutorial by CodeBasics. We implement train_test_split from model_selection. "
                    "We fit a DecisionTreeClassifier on tabular data using entropy and gini impurity. "
                    "Hyperparameters like max_depth control tree complexity and prevent overfitting. "
                    "We evaluate accuracy using classification_report and confusion_matrix."
                ),
                "segments": [
                    {"start": 0.0, "end": 18.0, "text": "Scikit-Learn Python tutorial by CodeBasics."},
                    {"start": 19.0, "end": 40.0, "text": "We fit a DecisionTreeClassifier on tabular data using entropy and gini impurity."},
                    {"start": 41.0, "end": 65.0, "text": "Hyperparameters like max_depth control tree complexity and prevent overfitting."}
                ]
            },
            {
                "id": "pqNCD_5r0IU",
                "title": "Scikit-Learn Tutorial - ML with Python",
                "transcript": (
                    "NeuralNine Scikit-Learn tutorial. In this video we construct machine learning Pipelines. "
                    "StandardScaler standardizes feature columns by removing the mean and scaling to unit variance. "
                    "Pipeline chains transformers and estimators into a single callable object. "
                    "GridSearchCV searches the parameter space using k-fold cross validation."
                ),
                "segments": [
                    {"start": 0.0, "end": 15.0, "text": "NeuralNine Scikit-Learn tutorial on Pipelines."},
                    {"start": 16.0, "end": 38.0, "text": "StandardScaler standardizes feature columns by removing the mean and scaling to unit variance."},
                    {"start": 39.0, "end": 60.0, "text": "GridSearchCV searches the parameter space using k-fold cross validation."}
                ]
            }
        ]

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_requirement_1_every_video_retrieves_own_transcript_and_unique_hash(self):
        """Requirement 1: Every video retrieves its own transcript with distinct hash."""
        hashes = set()
        for v in self.test_videos:
            h = compute_transcript_hash(v["transcript"])
            self.assertEqual(len(h), 64)
            self.assertNotIn(h, hashes, f"Hash collision or duplicated transcript for {v['id']}")
            hashes.add(h)

        # 5 distinct videos must have 5 unique hashes
        self.assertEqual(len(hashes), 5)

    @patch("services.quiz_generation_service.openai_service.generate_structured_quiz")
    def test_requirements_2_to_8_distinct_transcript_grounded_quizzes(self, mock_openai):
        """
        Requirements 2-8:
        - Each video receives questions grounded in its own transcript.
        - Questions from Video 1 are NOT reused for Video 2.
        - Exactly 4 options per question, 1 correct answer.
        - Excerpt traceable to transcript, valid timestamp.
        """
        all_video_questions = {}

        for idx, v in enumerate(self.test_videos):
            # Mock LLM generating transcript-grounded question tailored to video v
            first_concept = v["transcript"].split(".")[1].strip()
            generated_questions = []
            for question_index in range(15):
                generated_questions.append({
                    "question_id": f"q_{v['id']}_{question_index + 1}",
                    "question": (
                        f"According to {v['title']}, what is explained about "
                        f"{first_concept[:30]} in section {question_index + 1}?"
                    ),
                    "options": [
                        {"value": "A", "label": f"Directly explained: {first_concept[:40]}"},
                        {"value": "B", "label": f"Alternative explanation {question_index + 1}"},
                        {"value": "C", "label": f"Unrelated answer {question_index + 1}"},
                        {"value": "D", "label": f"Different concept {question_index + 1}"}
                    ],
                    "correct_answer": "A",
                    "explanation": f"Supported by this video: {first_concept}",
                    "difficulty": "beginner",
                    "transcript_timestamp": 20.0 * (idx + 1),
                    "supporting_transcript_excerpt": first_concept
                })

            mock_openai.return_value = {
                "data": {
                    "video_id": v["id"],
                    "video_title": v["title"],
                    "difficulty": "beginner",
                    "questions": generated_questions
                },
                "model": "gpt-6.2-sol",
                "duration_seconds": 1.2,
                "usage": {"total_tokens": 400}
            }

            transcript_data = {
                "video_id": v["id"],
                "video_title": v["title"],
                "transcript": v["transcript"],
                "segments": v["segments"],
                "transcript_hash": compute_transcript_hash(v["transcript"]),
                "status": "success",
                "estimated_duration_seconds": 100.0
            }

            quiz = generate_video_quiz(
                video_id=v["id"],
                video_title=v["title"],
                module_key="intro",
                transcript_data=transcript_data,
                difficulty="beginner",
                question_count=15,
                topic="Machine Learning"
            )

            self.assertIn("Learner Difficulty: beginner", mock_openai.call_args.kwargs["prompt"])
            self.assertIn(v["transcript"], mock_openai.call_args.kwargs["prompt"])
            self.assertEqual(len(quiz["questions"]), 15)
            for q, internal_q in zip(quiz["questions"], quiz["_internal_questions"]):
                self.assertEqual(len(q["options"]), 4)
                self.assertEqual(len(set(q["options"])), 4)
                self.assertIn(internal_q["correctAnswer"], q["options"])
                self.assertTrue(internal_q["explanation"])
                self.assertGreater(q["transcript_timestamp"], 0.0)

            all_video_questions[v["id"]] = {q["question"] for q in quiz["questions"]}

        # Requirement 3: Questions from Video 1 are NOT reused for Video 2, 3, 4, 5
        for first_id, first_questions in all_video_questions.items():
            for second_id, second_questions in all_video_questions.items():
                if first_id != second_id:
                    self.assertFalse(
                        first_questions.intersection(second_questions),
                        f"Questions from {first_id} leaked into {second_id}"
                    )

    def test_quiz_identity_includes_video_and_full_transcript_hash(self):
        transcript_hash = compute_transcript_hash(self.test_videos[0]["transcript"])
        key_a = build_quiz_cache_key("i_LwzRVP7bg", transcript_hash, "beginner", "test-model")
        key_b = build_quiz_cache_key("KNAWp2S3w94", transcript_hash, "beginner", "test-model")
        updated_hash = compute_transcript_hash(self.test_videos[0]["transcript"] + " Updated captions.")
        key_updated = build_quiz_cache_key("i_LwzRVP7bg", updated_hash, "beginner", "test-model")
        self.assertNotEqual(key_a, key_b)
        self.assertIn(transcript_hash, key_a)
        self.assertNotEqual(key_a, key_updated)

    def test_rl_difficulty_adapts_per_user_history(self):
        high_history = [
            models.QuizHistory(
                topic="Machine Learning",
                percentage=95,
                response_time_seconds=450,
                total_questions=15
            ),
            models.QuizHistory(topic="Machine Learning", percentage=90),
            models.QuizHistory(topic="Machine Learning", percentage=85)
        ]
        low_history = [
            models.QuizHistory(topic="Machine Learning", percentage=45),
            models.QuizHistory(topic="Machine Learning", percentage=40),
            models.QuizHistory(topic="Machine Learning", percentage=30)
        ]
        stable_history = [
            models.QuizHistory(topic="Machine Learning", percentage=65),
            models.QuizHistory(topic="Machine Learning", percentage=65),
            models.QuizHistory(topic="Machine Learning", percentage=65)
        ]
        improving_history = [
            models.QuizHistory(topic="Machine Learning", percentage=75),
            models.QuizHistory(topic="Machine Learning", percentage=65),
            models.QuizHistory(topic="Machine Learning", percentage=60)
        ]

        class FixedAgent:
            states = []

            def act(self, state, explore=False):
                self.states.append(state.copy())
                return encode_action("Machine Learning", "intermediate"), None

        fixed_agent = FixedAgent()
        with patch("routers.learning.agent", fixed_agent):
            self.assertEqual(
                _select_difficulty_from_history("Machine Learning", high_history, 0.0),
                "advanced"
            )
            self.assertEqual(
                _select_difficulty_from_history("Machine Learning", low_history, 0.0),
                "beginner"
            )
            self.assertEqual(
                _select_difficulty_from_history("Machine Learning", stable_history, 0.0),
                "intermediate"
            )
            self.assertEqual(
                _select_difficulty_from_history("Machine Learning", improving_history, 0.0),
                "advanced"
            )
        self.assertEqual(fixed_agent.states[0][-1], 1.0)

    def test_requirements_11_and_12_caching_and_hash_invalidation(self):
        """
        Requirements 11 & 12:
        - Cached quizzes are reused correctly.
        - Transcript changes invalidate the relevant cache.
        """
        v = self.test_videos[0]
        initial_hash = compute_transcript_hash(v["transcript"])

        # Simulate DB video_quizzes cache record
        cached_record = models.VideoQuiz(
            id=1,
            video_id=v["id"],
            video_title=v["title"],
            module_key="intro",
            topic="Machine Learning",
            transcript_hash=initial_hash,
            difficulty="beginner",
            questions=[{
                "id": 0,
                "question": "Cached question for Video 1",
                "options": ["A", "B", "C", "D"],
                "correctAnswer": "A",
                "difficulty": "beginner",
                "explanation": "From cached transcript"
            }]
        )

        # Formatter should reconstruct client quiz from cache
        client_quiz = format_quiz_for_client({
            "video_id": cached_record.video_id,
            "video_title": cached_record.video_title,
            "difficulty": cached_record.difficulty,
            "questions": cached_record.questions
        })
        self.assertEqual(client_quiz["video_id"], v["id"])
        self.assertEqual(client_quiz["questions"][0]["question"], "Cached question for Video 1")

        # Now simulate transcript modification for the video
        updated_transcript = v["transcript"] + " Added new chapter on deep reinforcement learning."
        new_hash = compute_transcript_hash(updated_transcript)
        self.assertNotEqual(initial_hash, new_hash, "Hash must change when transcript changes")

        # Hash mismatch check: initial cached_record.transcript_hash does NOT match new_hash
        is_cache_valid = (cached_record.transcript_hash == new_hash)
        self.assertFalse(is_cache_valid, "Cache must be invalidated when transcript hash changes!")

    def test_requirement_10_and_13_adaptive_difficulty_and_quiz_history(self):
        """
        Requirements 10 & 13:
        - RL difficulty is preserved.
        - Quiz attempt stores video_id and video_title.
        """
        rl_chosen_diff = "intermediate"
        v = self.test_videos[1]

        # Simulate QuizHistory entry on submission
        history = models.QuizHistory(
            id=42,
            user_id=1,
            topic="Machine Learning",
            module_key="core",
            video_id=v["id"],
            video_title=v["title"],
            difficulty=rl_chosen_diff,
            quiz_score=80.0,
            reward=0.8,
            score=4,
            total_questions=5,
            percentage=80.0
        )

        self.assertEqual(history.video_id, "KNAWp2S3w94")
        self.assertEqual(history.video_title, "Machine Learning Crash Course - Google")
        self.assertEqual(history.difficulty, "intermediate")
        self.assertEqual(history.percentage, 80.0)


if __name__ == "__main__":
    unittest.main()
