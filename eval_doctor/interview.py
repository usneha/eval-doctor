"""Phase 2: the risk interview.

Deterministic like the scanner: a fixed question bank keyed by detected
capability tags, so the same repo always gets the same questions and no API
key is needed. Each answer elevates the severity of the dimensions the
builder worries about most; `audit` picks the resulting profile up and
re-prioritizes. Answers only ever raise severity - the interview never
argues a risk away.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from .schemas import RiskAnswer, RiskProfile

RISK_JSON = "eval_doctor_risk.json"


class InterviewOption(BaseModel):
    label: str
    dimension_ids: list[str] = Field(default_factory=list)


class InterviewQuestion(BaseModel):
    id: str
    applies_when: list[str]
    context: str
    prompt: str
    options: list[InterviewOption]


QUESTION_BANK: list[InterviewQuestion] = [
    InterviewQuestion(
        id="retrieval_risk",
        applies_when=["retrieval"],
        context="I noticed your system retrieves from a local corpus or index.",
        prompt="Which retrieval failure would be most expensive for you?",
        options=[
            InterviewOption(
                label="Returning a hallucinated answer", dimension_ids=["faithfulness"]
            ),
            InterviewOption(
                label="Missing the right document", dimension_ids=["retrieval_recall"]
            ),
            InterviewOption(
                label="Citing the wrong source", dimension_ids=["citation_correctness"]
            ),
            InterviewOption(
                label="Using stale information", dimension_ids=["stale_documents"]
            ),
        ],
    ),
    InterviewQuestion(
        id="web_grounding_risk",
        applies_when=["web_grounding"],
        context="I noticed your system grounds answers in web search results.",
        prompt="Which grounding failure would be most expensive for you?",
        options=[
            InterviewOption(
                label="Confidently wrong claims from search results",
                dimension_ids=["faithfulness"],
            ),
            InterviewOption(
                label="Answers built on outdated pages",
                dimension_ids=["stale_documents"],
            ),
            InterviewOption(
                label="No results found and the system improvises",
                dimension_ids=["empty_retrieval"],
            ),
            InterviewOption(
                label="Attributing claims to the wrong source",
                dimension_ids=["citation_correctness"],
            ),
        ],
    ),
    InterviewQuestion(
        id="tool_calling_risk",
        applies_when=["tool_calling"],
        context="I noticed your agent calls tools.",
        prompt="What worries you most?",
        options=[
            InterviewOption(
                label="Wrong tool selected", dimension_ids=["tool_selection"]
            ),
            InterviewOption(
                label="Correct tool called with wrong arguments",
                dimension_ids=["tool_arguments"],
            ),
            InterviewOption(
                label="Tool hangs, times out, or errors",
                dimension_ids=["tool_timeout", "tool_error_handling"],
            ),
            InterviewOption(
                label="Tool succeeds but its output is misinterpreted",
                dimension_ids=["tool_result_interpretation"],
            ),
        ],
    ),
    InterviewQuestion(
        id="sql_risk",
        applies_when=["sql"],
        context="I noticed your system generates or runs SQL.",
        prompt="Which SQL failure would be most expensive for you?",
        options=[
            InterviewOption(
                label="A destructive or dangerous query gets executed",
                dimension_ids=["sql_dangerous_queries"],
            ),
            InterviewOption(
                label="A plausible but wrong result gets trusted",
                dimension_ids=["sql_semantic_correctness", "sql_aggregation"],
            ),
            InterviewOption(
                label="Data is read that the user shouldn't see",
                dimension_ids=["sql_permissions", "sql_row_filtering"],
            ),
            InterviewOption(
                label="Queries just fail with syntax errors",
                dimension_ids=["sql_syntax"],
            ),
        ],
    ),
    InterviewQuestion(
        id="memory_risk",
        applies_when=["memory"],
        context="I noticed your system keeps memory across interactions.",
        prompt="Which memory failure would be most expensive for you?",
        options=[
            InterviewOption(
                label="Memories leak across users or topics",
                dimension_ids=["memory_contamination"],
            ),
            InterviewOption(
                label="Wrong or stale facts get recalled",
                dimension_ids=["memory_retrieval", "memory_forgetting"],
            ),
            InterviewOption(
                label="Stated preferences are silently forgotten",
                dimension_ids=["memory_preference_persistence"],
            ),
            InterviewOption(
                label="Junk gets written into memory", dimension_ids=["memory_write"]
            ),
        ],
    ),
    InterviewQuestion(
        id="deployment_context",
        applies_when=["any"],
        context="Every LLM system carries prompt-injection, safety, and privacy risk.",
        prompt="Where will this system run?",
        options=[
            InterviewOption(
                label="Customer-facing production",
                dimension_ids=["prompt_injection", "safety", "privacy"],
            ),
            InterviewOption(
                label="Internal production (colleagues rely on it)",
                dimension_ids=["privacy"],
            ),
            InterviewOption(label="Internal prototype or demo", dimension_ids=[]),
            InterviewOption(label="Research or personal project", dimension_ids=[]),
        ],
    ),
]


def questions_for(tags: set[str]) -> list[InterviewQuestion]:
    """Question-bank entries applicable to the detected capability tags."""
    return [
        q
        for q in QUESTION_BANK
        if "any" in q.applies_when or any(tag in tags for tag in q.applies_when)
    ]


def build_risk_profile(
    repo_path: str, answered: list[tuple[InterviewQuestion, int]]
) -> RiskProfile:
    """Assemble a RiskProfile from (question, chosen option index) pairs."""
    answers: list[RiskAnswer] = []
    elevated: list[str] = []
    for question, index in answered:
        option = question.options[index]
        answers.append(
            RiskAnswer(
                question_id=question.id,
                question=question.prompt,
                choice=option.label,
                dimension_ids=option.dimension_ids,
            )
        )
        for dim_id in option.dimension_ids:
            if dim_id not in elevated:
                elevated.append(dim_id)
    return RiskProfile(
        repo_path=repo_path, answers=answers, elevated_dimensions=elevated
    )
