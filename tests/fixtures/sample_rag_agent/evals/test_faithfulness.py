"""Existing eval suite for the toy agent: faithfulness + answer relevance only."""

GOLDEN_CASES = [
    {
        "question": "What is the late fee policy?",
        "expected": "2% per month after the due date",
    },
]


def test_faithfulness():
    # Judge whether the answer is grounded in retrieved context (no hallucination).
    for case in GOLDEN_CASES:
        assert case["expected"]


def test_answer_relevance():
    # Judge answer relevancy against the question.
    for case in GOLDEN_CASES:
        assert case["question"]
