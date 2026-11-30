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
    {
        "id": "cq_js_debounce_count",
        "skill": "JavaScript",
        "sub_skill": "JavaScript Core",
        "difficulty": "easy",
        "title": "Flatten Nested Array (One Level)",
        "problem_statement": (
            "Given a list of integers `nums` and an integer `k`, return the sum of the first `k` elements "
            "or the sum of all elements if `k` exceeds the list length."
        ),
        "language": "javascript",
        "function_name": "sumFirstK",
        "starter_code": "function sumFirstK(nums, k) {\n  // Write your solution here\n}\n",
        "sample_tests": [
            {"args": [[10, 20, 30, 40], 2], "expected": 30, "description": "First 2 elements"},
            {"args": [[5, 5], 5], "expected": 10, "description": "k exceeds length"},
        ],
        "hidden_tests": [
            {"args": [[1, 2, 3], 0], "expected": 0},
            {"args": [[-2, 7, 3], 3], "expected": 8},
        ],
        "time_limit_seconds": 5.0,
        "memory_limit_mb": 128,
        "source": "bank",
    },
    {
        "id": "cq_java_max_profit",
        "skill": "Java",
        "sub_skill": "Java Core",
        "difficulty": "easy",
        "title": "Best Time to Buy and Sell Stock",
        "problem_statement": (
            "Given an array `prices` where `prices[i]` is the stock price on day `i`, return the maximum "
            "profit you can achieve from one buy and one later sell. Return 0 if no profit is possible."
        ),
        "language": "java",
        "function_name": "maxProfit",
        "starter_code": (
            "import java.util.*;\n\n"
            "class Solution {\n"
            "    public static int maxProfit(int[] prices) {\n"
            "        // Write your solution here\n"
            "        return 0;\n"
            "    }\n"
            "}\n"
        ),
        "sample_tests": [
            {"args": [[7, 1, 5, 3, 6, 4]], "expected": 5, "description": "Buy at 1, sell at 6"},
            {"args": [[7, 6, 4, 3, 1]], "expected": 0, "description": "Decreasing prices"},
        ],
        "hidden_tests": [
            {"args": [[2, 4, 1]], "expected": 2},
            {"args": [[1]], "expected": 0},
        ],
        "time_limit_seconds": 5.0,
        "memory_limit_mb": 256,
        "source": "bank",
    },
    {
        "id": "cq_dsa_binary_search",
        "skill": "DSA",
        "sub_skill": "Searching",
        "difficulty": "easy",
        "title": "Binary Search in Sorted Array",
        "problem_statement": (
            "Given a sorted list of unique integers `nums` and an integer `target`, return the 0-based index "
            "of `target` if it exists, otherwise return `-1`. Aim for O(log n) time complexity."
        ),
        "language": "python",
        "function_name": "binary_search",
        "starter_code": "def binary_search(nums, target):\n    # Write your solution here\n    pass\n",
        "sample_tests": [
            {"args": [[-1, 0, 3, 5, 9, 12], 9], "expected": 4, "description": "Target present"},
            {"args": [[-1, 0, 3, 5, 9, 12], 2], "expected": -1, "description": "Target absent"},
        ],
        "hidden_tests": [
            {"args": [[5], 5], "expected": 0},
            {"args": [[1, 3, 5, 7], 1], "expected": 0},
        ],
        "time_limit_seconds": 5.0,
        "memory_limit_mb": 128,
        "source": "bank",
    },
    {
        "id": "cq_dsa_max_subarray",
        "skill": "DSA",
        "sub_skill": "Arrays & Dynamic Programming",
        "difficulty": "medium",
        "title": "Maximum Subarray Sum (Kadane's Algorithm)",
        "problem_statement": (
            "Given a non-empty integer array `nums`, find the contiguous subarray with the largest sum "
            "and return its sum."
        ),
        "language": "python",
        "function_name": "max_subarray",
        "starter_code": "def max_subarray(nums):\n    # Write your solution here\n    pass\n",
        "sample_tests": [
            {"args": [[-2, 1, -3, 4, -1, 2, 1, -5, 4]], "expected": 6, "description": "Subarray [4,-1,2,1]"},
            {"args": [[1]], "expected": 1, "description": "Single element"},
        ],
        "hidden_tests": [
            {"args": [[5, 4, -1, 7, 8]], "expected": 23},
            {"args": [[-5, -2, -9]], "expected": -2},
        ],
        "time_limit_seconds": 5.0,
        "memory_limit_mb": 128,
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
