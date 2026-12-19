from collections import Counter
from graphlib import CycleError, TopologicalSorter
import json
import sqlite3
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, model_validator

from .db import new_id, now

Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Level = Annotated[int, Field(strict=True, ge=0, le=5)]
PositiveCount = Annotated[int, Field(strict=True, gt=0)]


class Skill(BaseModel):
    id: Identifier
    title: Label
    priority: Annotated[int, Field(strict=True, ge=0)] = 0
    target_level: Level
    prerequisites: list[Identifier]
    criteria: str = Field(min_length=1)
    diagnostic_question: str = Field(min_length=1, max_length=1500)
    mastery_criteria: dict[str, str]

    @model_validator(mode="after")
    def validate_rubric(self):
        if set(self.mastery_criteria) != {"1", "2", "3", "4", "5"} or any(
            not criterion.strip() for criterion in self.mastery_criteria.values()
        ):
            raise ValueError("Every skill needs mastery criteria for levels 1 through 5")
        return self


class Branch(BaseModel):
    id: Identifier
    title: Label
    skill_ids: list[Identifier] = Field(min_length=1)


class Day(BaseModel):
    day: PositiveCount
    skill_ids: list[Identifier]
    minutes: dict[Label, PositiveCount] = Field(min_length=1)


class Curriculum(BaseModel):
    id: Identifier
    version: Identifier
    title: Label
    days: PositiveCount
    minutes_per_day: PositiveCount
    skills: list[Skill] = Field(min_length=1)
    branches: list[Branch] = Field(min_length=1)
    days_plan: list[Day] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_graph(self):
        graph = {skill.id: skill.prerequisites for skill in self.skills}
        if len(graph) != len(self.skills):
            raise ValueError("Skill IDs must be unique")
        if len({branch.id for branch in self.branches}) != len(self.branches):
            raise ValueError("Branch IDs must be unique")
        if any(set(refs) - graph.keys() for refs in graph.values()):
            raise ValueError("All prerequisites must reference existing skills")
        try:
            tuple(TopologicalSorter(graph).static_order())
        except CycleError as error:
            raise ValueError("The prerequisite graph must be acyclic") from error

        membership = Counter(skill for branch in self.branches for skill in branch.skill_ids)
        if membership != Counter(graph.keys()):
            raise ValueError("Each skill must appear in exactly one curriculum branch")
        if len(self.days_plan) != self.days or {day.day for day in self.days_plan} != set(
            range(1, self.days + 1)
        ):
            raise ValueError("The daily plan must list each day exactly once")
        for day in self.days_plan:
            if set(day.skill_ids) - graph.keys():
                raise ValueError("Daily plans must reference existing skills")
            if sum(day.minutes.values()) != self.minutes_per_day:
                raise ValueError("Daily minutes must add up to the curriculum's minutes per day")
        return self


class CurriculumConflict(Exception):
    """A different document already owns this curriculum version."""


def import_curriculum(connection: sqlite3.Connection, document: dict) -> Curriculum:
    curriculum = Curriculum.model_validate(document)
    serialized = json.dumps(document, sort_keys=True, ensure_ascii=False)
    existing = connection.execute(
        "SELECT document FROM curricula WHERE id = ? AND version = ?",
        (curriculum.id, curriculum.version),
    ).fetchone()
    if existing:
        if existing["document"] != serialized:
            raise CurriculumConflict("Change the version to import changed curriculum content")
        return curriculum

    connection.execute(
        "INSERT INTO curricula VALUES (?, ?, ?, ?)",
        (curriculum.id, curriculum.version, serialized, now()),
    )
    connection.executemany(
        """INSERT INTO skills
           (id, curriculum_id, version, external_id, title, target_level, prerequisites_json, criteria_json)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                new_id(),
                curriculum.id,
                curriculum.version,
                skill.id,
                skill.title,
                skill.target_level,
                json.dumps(skill.prerequisites),
                json.dumps({"criteria": skill.criteria, "mastery": skill.mastery_criteria}),
            )
            for skill in curriculum.skills
        ],
    )
    return curriculum
