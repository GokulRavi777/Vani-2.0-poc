"""
Initial Coding Question Bank Seeder for the Standalone Coding Platform.
"""

import json
from sqlalchemy.orm import Session
from coding_platform.models import CodingQuestion

SEED_QUESTIONS = [
    {
        "id": "cq_two_sum",
        "skill": "Python",
        "sub_skill": "Python Core",
        "difficulty": "easy",
        "title": "Two Sum Indices",
        "problem_statement": (
            "Given a list of integers `nums` and an integer `target`, return the indices `[i, j]` "
            "of the two numbers such that they add up to `target`. Assume each input has exactly one solution "
            "and you may not use the same element twice."
        ),
        "language": "python",
        "function_name": "two_sum",
        "starter_code": "def two_sum(nums, target):\n    # Write your solution here\n    pass\n",
        "sample_tests": [
            {"args": [[2, 7, 11, 15], 9], "expected": [0, 1], "description": "Standard pair at start"},
            {"args": [[3, 2, 4], 6], "expected": [1, 2], "description": "Non-adjacent indices"},
        ],
        "hidden_tests": [
            {"args": [[3, 3], 6], "expected": [0, 1]},
            {"args": [[-1, -2, -3, -4, -5], -8], "expected": [2, 4]},
        ],
        "time_limit_seconds": 5.0,
        "memory_limit_mb": 128,
        "source": "bank",
    },
    {
        "id": "cq_valid_parentheses",
        "skill": "Python",
        "sub_skill": "Python Core",
        "difficulty": "easy",
        "title": "Valid Parentheses",
        "problem_statement": (
            "Given a string `s` containing only the characters '(', ')', '{', '}', '[' and ']', "
            "return True if the input string is valid (brackets closed in the correct order), else False."
        ),
        "language": "python",
        "function_name": "is_valid",
        "starter_code": "def is_valid(s):\n    # Write your solution here\n    pass\n",
        "sample_tests": [
            {"args": ["()[]{}"], "expected": True, "description": "All three bracket types"},
            {"args": ["(]"], "expected": False, "description": "Mismatched closing bracket"},
        ],
        "hidden_tests": [
            {"args": ["([{}])"], "expected": True},
            {"args": ["((("], "expected": False},
            {"args": [""], "expected": True},
        ],
        "time_limit_seconds": 5.0,
        "memory_limit_mb": 128,
        "source": "bank",
    },
    {
        "id": "cq_group_anagrams",
        "skill": "Python",
        "sub_skill": "Data Science",
        "difficulty": "medium",
        "title": "Top K Frequent Elements",
        "problem_statement": (
            "Given a non-empty list of integers `nums` and an integer `k`, return the `k` most frequent "
            "elements sorted in descending order of frequency (break ties by smaller integer first)."
        ),
        "language": "python",
        "function_name": "top_k_frequent",
        "starter_code": "def top_k_frequent(nums, k):\n    # Write your solution here\n    pass\n",
        "sample_tests": [
            {"args": [[1, 1, 1, 2, 2, 3], 2], "expected": [1, 2], "description": "Basic frequency ranking"},
            {"args": [[4], 1], "expected": [4], "description": "Single element"},
        ],
        "hidden_tests": [
            {"args": [[5, 5, 6, 6, 7], 2], "expected": [5, 6]},
            {"args": [[-1, -1, 2, 2, 2, 3], 1], "expected": [2]},
        ],
        "time_limit_seconds": 5.0,
        "memory_limit_mb": 256,
        "source": "bank",
    },
    {
        "id": "cq_merge_intervals",
        "skill": "Python",
        "sub_skill": "Machine Learning",
        "difficulty": "medium",
        "title": "Merge Overlapping Intervals",
        "problem_statement": (
            "Given a list of intervals `[[start, end], ...]`, merge all overlapping intervals and "
            "return a sorted list of non-overlapping intervals."
        ),
        "language": "python",
        "function_name": "merge_intervals",
        "starter_code": "def merge_intervals(intervals):\n    # Write your solution here\n    pass\n",
        "sample_tests": [
            {"args": [[[1, 3], [2, 6], [8, 10], [15, 18]]], "expected": [[1, 6], [8, 10], [15, 18]], "description": "Partial overlap"},
            {"args": [[[1, 4], [4, 5]]], "expected": [[1, 5]], "description": "Touching boundaries"},
        ],
        "hidden_tests": [
            {"args": [[[5, 7], [1, 3], [2, 6]]], "expected": [[1, 7]]},
            {"args": [[]], "expected": []},
        ],
        "time_limit_seconds": 5.0,
        "memory_limit_mb": 256,
        "source": "bank",
    },
]


def seed_coding_questions(db: Session) -> int:
    """Seeds default coding questions into the database if missing."""
    inserted = 0
    for item in SEED_QUESTIONS:
        exists = db.query(CodingQuestion).filter(CodingQuestion.id == item["id"]).first()
        if not exists:
            row = CodingQuestion(
                id=item["id"],
                skill=item["skill"],
                sub_skill=item["sub_skill"],
                difficulty=item["difficulty"],
                title=item["title"],
                problem_statement=item["problem_statement"],
                language=item["language"],
                function_name=item["function_name"],
                starter_code=item["starter_code"],
                sample_tests_json=json.dumps(item["sample_tests"]),
                hidden_tests_json=json.dumps(item["hidden_tests"]),
                time_limit_seconds=item["time_limit_seconds"],
                memory_limit_mb=item["memory_limit_mb"],
                source=item["source"],
            )
            db.add(row)
            inserted += 1
    if inserted:
        db.commit()
    return inserted
