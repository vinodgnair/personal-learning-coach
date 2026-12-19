from dataclasses import dataclass
import re
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, Field

PROMPT_VERSION = "tutor-policy-2.0-mock-3"
PILOT_CURRICULUM = ("ai-solutions-architect", "2.0")
PILOT_BRANCH = "branch-1"
DIAGNOSTIC_LIMIT_MINUTES = 60
FAILURES_BEFORE_EXPLANATION = 2


@dataclass(frozen=True)
class Question:
    skill: str
    scenario: str
    text: str
    target_level: int
    transfer: bool = False
    edge_case: bool = False


DIAGNOSTIC = (
    Question("narrative", "client-fit", "What experience would you lead with to explain your fit for a client-facing AI consulting role?", 1),
    Question("resume", "prior-decision", "What trade-off did you personally evaluate in a real project decision?", 2),
    Question("narrative", "skeptical-sponsor", "How would you establish credibility with a sponsor who asks which parts of an AI delivery you have personally owned?", 3),
)

LEARNING = {
    "narrative": (
        Question("narrative", "delivery-risk", "How would you introduce yourself to a client whose main concern is delivery risk?", 3),
        Question("narrative", "no-production-ai", "How would you respond to an executive who asks for production AI experience when your relevant example comes from a non-AI project?", 3),
        Question("narrative", "confidential-engagement", "How would you explain your contribution to a previous engagement when a confidentiality agreement limits the details you can share?", 4, transfer=True),
        Question("narrative", "contested-attribution", "How would you explain to a new consultant how to defend a delivery claim when a former collaborator disputes who made the critical decision?", 5, transfer=True, edge_case=True),
        Question("narrative", "opening-summary", "What is one verified responsibility you would include in a short professional introduction?", 2),
    ),
    "resume": (
        Question("resume", "design-ownership", "How would you defend a design decision when the interviewer wants to know which part you personally owned?", 3),
        Question("resume", "missing-measurements", "How would you defend a design decision when you have no reliable measurements of the outcome?", 3),
        Question("resume", "changed-constraints", "How would you revisit a real design decision if the business constraint that originally drove it no longer applies?", 4, transfer=True),
        Question("resume", "rollback-unavailable", "How would you teach a new architect to defend a real design decision if a later rollout removed the fallback you originally relied on?", 5, transfer=True, edge_case=True),
        Question("resume", "responsibility-summary", "What was your responsibility in one architecture decision you could discuss in an interview?", 2),
    ),
}

RECALL = {
    "narrative": (
        Question("narrative", "joint-delivery", "How would you describe your role to a client after several teams jointly delivered the result?", 3),
        Question("narrative", "team-transition", "How would you explain a project's outcome when you handed responsibility to another team before launch?", 4, transfer=True),
        Question("narrative", "withdrawn-result", "How would you teach a colleague to defend a project narrative when later evidence contradicts a result they previously cited?", 5, transfer=True, edge_case=True),
        Question("narrative", "restricted-demo", "How would you substantiate your role when a new customer requests a demo of work you no longer have access to?", 4, transfer=True),
        Question("narrative", "changed-outcome-measure", "How would you teach a colleague to explain past results when the customer later changed how success was measured?", 5, transfer=True, edge_case=True),
    ),
    "resume": (
        Question("resume", "implementation-handoff", "How would you defend a design decision you made when a different team implemented it?", 3),
        Question("resume", "unexpected-operating-cost", "How would you defend the original alternatives if operating costs later exceeded the assumption that drove the decision?", 4, transfer=True),
        Question("resume", "conflicting-outcomes", "How would you teach a new architect to defend their decision when it improved reliability but unexpectedly broke a different business objective?", 5, transfer=True, edge_case=True),
        Question("resume", "regulatory-change", "How would you revisit a previous design decision if a new retention obligation made the chosen data model unsuitable?", 4, transfer=True),
        Question("resume", "partial-migration", "How would you teach a colleague to defend their plan when only part of the platform can move and the migration deadline is fixed?", 5, transfer=True, edge_case=True),
    ),
}

ASSISTANCE = {
    "narrative": {
        2: "Focus on the part of the example that you personally owned.",
        3: "Pair one verified action with the client's concern. Describe what you observed and where your role ended.",
        4: "A concise account names the client's concern, one verified action you owned, and the evidence you can share about its result.",
        5: "Start with the client's concern. Describe one relevant decision you personally owned and one outcome you can verify. If the case involved evaluation or exposure, describe that scope precisely.",
    },
    "resume": {
        2: "Focus on the constraint that made the decision difficult.",
        3: "Name the alternative you considered and explain which constraint made it less suitable.",
        4: "A defensible account identifies your role, the options, and the constraint that made one option preferable.",
        5: "State the constraint and ownership first, compare two alternatives, then explain your decision and what evidence supports the outcome. If measurements are unavailable, distinguish observations from unknowns.",
    },
}


Outcome = Literal["demonstrated", "practice", "clarify"]


class Evaluation(BaseModel):
    skill_id: str
    proposed_level: int = Field(strict=True, ge=0, le=5)
    outcome: Outcome
    evidence_quotes: list[str] = Field(max_length=2)
    strength: str | None = Field(default=None, max_length=300)
    gap: str | None = Field(default=None, max_length=300)
    misconception: str | None = Field(default=None, max_length=300)
    transfer_quote: str | None = Field(default=None, max_length=500)
    edge_case_quote: str | None = Field(default=None, max_length=500)
    teach_back_quote: str | None = Field(default=None, max_length=500)
    rubric: "InterviewRubric | None" = None
    unverified_claims: list[str] = Field(default_factory=list, max_length=3)
    artifact_observation: Literal["structure", "assumptions", "validation"] | None = None


RubricScore = Annotated[int, Field(ge=0, le=4, strict=True)]


class InterviewRubric(BaseModel):
    accuracy: RubricScore | None = None
    systems: RubricScore | None = None
    application: RubricScore | None = None
    tradeoffs: RubricScore | None = None
    communication: RubricScore | None = None


@dataclass(frozen=True)
class EvaluationInput:
    mode: str
    skill_id: str
    question: str
    criteria: str
    target_level: int
    assistance_level: int
    answer: str
    artifact_kind: str | None = None
    artifact_text: str | None = None
    verified_facts: tuple[str, ...] = ()
    experience_question: bool = False
    prior_answers: tuple[str, ...] = ()
    prior_evidence: tuple[dict, ...] = ()


class Evaluator(Protocol):
    model_id: str

    def evaluate(self, request: EvaluationInput) -> Evaluation: ...


class MockEvaluator:
    """Fixed demo responses exercise both paths without evaluating real competence."""

    model_id = "mock"

    def evaluate(self, request: EvaluationInput) -> Evaluation:
        submitted = request.answer or request.artifact_text or ""
        walkthrough = submitted.startswith("[demo-strong] ") and len(submitted.split()) >= 5
        demonstrated = len(submitted.split()) >= 12
        if request.mode == "recall" and not (demonstrated or walkthrough):
            return Evaluation(
                skill_id=request.skill_id, proposed_level=0, outcome="clarify", evidence_quotes=[]
            )
        quote = submitted[:100]
        return Evaluation(
            skill_id=request.skill_id,
            proposed_level=request.target_level if walkthrough else min(request.target_level, 2) if demonstrated else 0,
            outcome="demonstrated" if demonstrated or walkthrough else "practice",
            evidence_quotes=[quote],
            strength="The demo recorded your answer." if demonstrated or walkthrough else None,
            gap=None if demonstrated or walkthrough else "For this practice path, add a specific example and your role.",
            transfer_quote=quote if walkthrough and request.target_level >= 4 else None,
            edge_case_quote=quote if walkthrough and request.target_level == 5 else None,
            teach_back_quote=quote if walkthrough and request.target_level == 5 else None,
            rubric=InterviewRubric(accuracy=2, systems=2, application=2, tradeoffs=2, communication=2)
            if demonstrated and request.mode == "interview" else None,
            unverified_claims=[request.answer[:100]] if request.experience_question and request.answer
            and not any(fact in request.answer for fact in request.verified_facts) else [],
            artifact_observation="structure" if request.artifact_text else None,
        )

    def explain(self, request) -> str:
        from .text_content import EXPLANATIONS

        terms = request.question.lower()
        for topic, explanation in EXPLANATIONS.items():
            if re.search(r"\b" + re.escape(topic) + r"\b", terms):
                return explanation
        if request.criterion:
            return f"The curriculum covers {request.skill_title}. {request.criterion}"
        return "The mock can outline topics named in the curriculum. Choose a curriculum skill or use tutoring for guided practice."


def validate_evaluation(evaluation: Evaluation, request: EvaluationInput) -> Evaluation:
    evaluated = Evaluation.model_validate(evaluation)
    observations = [evaluated.transfer_quote, evaluated.edge_case_quote, evaluated.teach_back_quote]
    quotes = [*evaluated.evidence_quotes, *(quote for quote in observations if quote is not None)]
    if evaluated.skill_id != request.skill_id or any(
        not quote.strip() or not any(quote in source for source in (request.answer, request.artifact_text or ""))
        for quote in quotes
    ):
        raise ValueError("Evaluation does not match the submitted answer")
    if any(not claim.strip() or claim not in request.answer or claim in request.verified_facts
           for claim in evaluated.unverified_claims):
        raise ValueError("Unverified claims must come from the learner's answer")
    return evaluated
