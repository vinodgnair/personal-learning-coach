from dataclasses import dataclass
import re
from typing import Literal

from .tutor import DIAGNOSTIC, LEARNING, RECALL, PILOT_BRANCH, PILOT_CURRICULUM, Question

InterviewTrack = Literal["resume", "architecture", "discovery"]
CourseMode = Literal["timeboxed", "mastery"]
FeedbackPolicy = Literal["question", "session"]


def subject(title: str) -> str:
    return " ".join(title.replace("?", "").split())[:150]


def branch_for(document, skill_key):
    return next(branch for branch in document["branches"] if skill_key in branch["skill_ids"])


def diagnostic(document, branch) -> tuple[Question, ...]:
    if (document["id"], document["version"]) == PILOT_CURRICULUM and branch["id"] == PILOT_BRANCH:
        return DIAGNOSTIC
    skills = {skill["id"]: subject(skill["title"]) for skill in document["skills"]}
    prompts = (
        "What problem does {topic} solve?",
        "How would you explain the mechanism behind {topic} to a new colleague?",
        "How would you use {topic} for a team moving from a prototype to its first production rollout?",
        "How would a strict recovery requirement affect your approach to {topic}?",
        "How would you defend an alternative approach to {topic} when the budget is reduced?",
    )
    keys = branch["skill_ids"]
    count = min(5, max(3, len(keys)))
    return tuple(
        Question(keys[i % len(keys)], f"diagnostic-{i}", prompts[i].format(topic=skills[keys[i % len(keys)]]), min(i + 1, 3))
        for i in range(count)
    )


PRACTICE_CASES = (
    (1, "basic-purpose", "What problem would {topic} address for a team building its first internal application?"),
    (2, "handoff", "How would you explain the mechanism behind {topic} to the team taking over support?"),
    (3, "new-production", "How would you apply {topic} during a rollout with only one maintenance window?"),
    (4, "intermittent-connection", "What component and state changes would your design show for {topic} when the client can go offline midway through an operation?"),
    (4, "restricted-data", "How would you apply {topic} if customer data cannot leave the customer's own infrastructure?"),
    (5, "failover-budget", "How would you teach a colleague to defend their approach to {topic} when the fallback also fails and the recovery budget is already exhausted?"),
    (5, "regional-isolation", "How would you teach a colleague to defend their design for {topic} when a regional outage isolates active users from shared services?"),
    (1, "customer-brief", "What outcome would lead a small support team to consider {topic}?"),
    (2, "vendor-handoff", "How would you explain what changes with {topic} when a vendor takes over the operations workflow?"),
    (3, "audit-ready", "How would you apply {topic} if an auditor needs clear ownership of every production change?"),
)

REVIEW_CASES = (
    (1, "onboarding", "How would you explain why {topic} matters to a customer who has never operated this kind of system?"),
    (2, "manual-handoff", "How would {topic} work when an automated step still depends on approval from a human operator?"),
    (3, "split-ownership", "How would you apply {topic} when separate teams own the two sides of the interface?"),
    (4, "burst-demand", "How would you apply {topic} when incoming demand triples but infrastructure capacity stays fixed?"),
    (4, "no-migration-window", "How would you use {topic} when customer traffic cannot be interrupted during a migration?"),
    (5, "mixed-deployment", "How would you teach another architect to defend their approach to {topic} when old and new system versions must coexist and rollback is unavailable?"),
    (5, "delayed-signal", "How would you teach another architect to defend their approach to {topic} when failure alerts arrive only after users have seen inconsistent results?"),
)


def bank(document, key, *, recall=False) -> tuple[Question, ...]:
    existing = RECALL if recall else LEARNING
    if (document["id"], document["version"]) == PILOT_CURRICULUM and key in existing:
        return existing[key]
    skill = next(item for item in document["skills"] if item["id"] == key)
    topic = subject(skill["title"])
    return tuple(
        Question(key, ("review-" if recall else "learn-") + scenario, text.format(topic=topic),
                 level, transfer=level >= 4, edge_case=level == 5)
        for level, scenario, text in (REVIEW_CASES if recall else PRACTICE_CASES)
    )


INTERVIEWS = {
    "resume": (
        "What architecture decision from your own work best illustrates the responsibility you held?",
        "What alternative did you consider for that decision and what constraint drove your choice?",
        "What could you verify about the outcome if an interviewer asked where your involvement ended?",
    ),
    "architecture": (
        "How would you design an internal knowledge assistant whose source documents have different access controls?",
        "How would the knowledge assistant handle document permission revocation while a user is signed in?",
        "How would you demonstrate production readiness while operating within a fixed latency budget?",
    ),
    "discovery": (
        "What would you ask a customer who requests an AI chatbot for their support team?",
        "How would you test feasibility if the customer cannot share production conversations during discovery?",
        "What outcome would you agree with the sponsor before recommending further investment?",
    ),
}
INTERVIEW_SKILLS = {"resume": "resume", "architecture": "rag", "discovery": "discovery"}

EXPLANATIONS = {
    "rag": "Retrieval-augmented generation searches an external collection for relevant material and gives that material to the model as context for its answer. It helps when source information changes and the application needs to show where an answer came from. A retrieval miss or stale permission check can still produce a poor answer.",
    "embeddings": "An embedding represents an item as a vector whose location captures patterns learned from data. In semantic search, the system compares the query vector with document vectors. Exact IDs and unusual terms can still benefit from lexical search, which is why many systems combine both methods.",
    "idempotency": "An operation is idempotent when repeating it has the same intended effect as applying it once. A submission endpoint can store an idempotency key with the first transaction and return the existing result if that request is retried.",
    "llm": "A language model predicts likely next tokens based on the tokens already in its context. Attention helps the model relate different parts of that context. A plausible sequence can still be factually wrong, so important claims need independent evidence.",
    "mcp": "The Model Context Protocol defines a way for an application to discover and call capabilities exposed by servers. The host application still decides which capabilities are trusted, authorized, and appropriate for a task.",
}

FINAL_CONSTRAINTS = (
    ("customer identities cannot leave the customer's network", "a formerly trusted integration loses access"),
    ("the team must support both old and new versions during launch", "the old version cannot be restored"),
    ("the operating budget is reduced after the design is approved", "traffic arrives in unexpected bursts"),
    ("the customer must use manual approval for critical changes", "an approval goes missing during an outage"),
)


def final_question(document, position: int, round_number: int) -> Question:
    skills = document["skills"]
    count = len(FINAL_CONSTRAINTS)
    constraint = FINAL_CONSTRAINTS[(round_number - 1) // count][0]
    edge = FINAL_CONSTRAINTS[(round_number - 1) % count][1]
    if position > len(skills):
        topics = [subject(item["title"]) for item in sorted(skills, key=lambda item: -item.get("priority", 0))[:3]]
        joined = ", ".join(topics)
        return Question(skills[0]["id"], f"integrative-{round_number}",
                        f"What architecture would you propose for a service that combines {joined} when {constraint} and {edge}?",
                        4, transfer=True)
    skill = skills[position - 1]
    topic = subject(skill["title"])
    target = skill["target_level"]
    if target == 5:
        question = f"How would you teach another architect to defend a plan for {topic} when {constraint} and {edge}?"
    else:
        question = f"How would you apply {topic} for a team whose first pilot must succeed when {constraint} and {edge}?"
    return Question(skill["id"], f"final-{round_number}-{position}", question,
                    target, transfer=target >= 4, edge_case=target == 5)


def intent_for(text: str) -> str:
    if re.match(r"\s*(?:please\s+)?(?:tutor me|coach me|start (?:a |an )?(?:course|learning|tutoring))\b", text, re.I):
        return "tutor"
    if re.match(r"\s*(?:please\s+)?(?:explain|define|what (?:is|are)|how does)\b", text, re.I):
        return "quick"
    return "clarify"


@dataclass(frozen=True)
class ExplanationInput:
    question: str
    skill_title: str | None
    criterion: str | None


def explanation_input(text: str, document) -> ExplanationInput:
    words = set(re.findall(r"[a-z0-9]+", text.lower()))
    skill = next((
        item for item in document["skills"]
        if set(re.findall(r"[a-z0-9]+", item["title"].lower())) <= words
    ), None)
    return ExplanationInput(text, skill["title"] if skill else None, skill["criteria"] if skill else None)


def requested_branch(document, text):
    words = set(re.findall(r"[a-z0-9]+", text.lower()))
    for skill in document["skills"]:
        title = set(re.findall(r"[a-z0-9]+", skill["title"].lower()))
        if skill["id"].lower() in words or title <= words:
            return branch_for(document, skill["id"])["id"]
    return None
