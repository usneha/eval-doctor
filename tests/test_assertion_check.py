from eval_doctor.assertion_check import assertion_gap, assertion_gaps


def test_real_threshold_assert_can_fail():
    src = """
def test_faithfulness():
    score = judge(answer, context)
    assert score >= 0.8
"""
    assert assertion_gap(src) is None


def test_comparison_against_expected_value_can_fail():
    src = """
def test_answer():
    assert answer(q) == "2% per month"
"""
    assert assertion_gap(src) is None


def test_truthiness_assert_is_existence_only():
    # The shape in tests/fixtures/sample_rag_agent/evals/test_faithfulness.py:
    # the golden case is a literal, so the assert is green by construction.
    src = """
GOLDEN_CASES = [{"question": "q", "expected": "a"}]


def test_faithfulness():
    for case in GOLDEN_CASES:
        assert case["expected"]
"""
    assert assertion_gap(src) == (
        "asserts only that a value exists, not that it is correct"
    )


def test_constant_assert_never_fails():
    assert assertion_gap("def test_x():\n    assert True\n") == (
        "asserts a literal constant"
    )


def test_not_none_and_non_negative_are_existence_only():
    assert assertion_gap("def test_x():\n    assert score is not None\n")
    assert assertion_gap("def test_x():\n    assert score >= 0\n")


def test_positive_count_can_fail():
    # `> 0` on a retrieval count is a real empty-retrieval check, unlike `>= 0`.
    assert assertion_gap("def test_x():\n    assert len(retrieved) > 0\n") is None


def test_file_without_assertions():
    src = """
def test_faithfulness():
    score = judge(answer, context)
    print(score)
"""
    assert assertion_gap(src) == "contains no assertion"


def test_unittest_assertion_counts():
    src = """
class T(TestCase):
    def test_faithfulness(self):
        self.assertGreater(judge(answer), 0.8)
"""
    assert assertion_gap(src) is None


def test_skipped_test_does_not_count():
    src = """
@pytest.mark.skip(reason="flaky judge")
def test_faithfulness():
    assert judge(answer) >= 0.8
"""
    assert assertion_gap(src) == "every test in the file is skipped"


def test_module_level_skip():
    src = """
pytestmark = pytest.mark.skip

def test_faithfulness():
    assert judge(answer) >= 0.8
"""
    assert assertion_gap(src) == "every test in the file is skipped"


def test_one_real_assert_clears_the_file():
    src = """
def test_present():
    assert answer


def test_faithfulness():
    assert judge(answer) >= 0.8
"""
    assert assertion_gap(src) is None


def test_unparseable_file_is_left_alone():
    assert assertion_gap("def test_x(:\n") is None


def test_gaps_skips_non_python_eval_files():
    gaps = assertion_gaps({"evals/cases.yaml": "- question: q", "e.py": "x = 1"})
    assert set(gaps) == {"e.py"}
