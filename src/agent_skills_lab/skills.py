from __future__ import annotations

import math
import re
from pathlib import Path

import yaml

from agent_skills_lab.schemas import Skill

WORD_RE = re.compile(r"[a-z0-9][a-z0-9_-]*", re.IGNORECASE)


def tokenize(text: str) -> set[str]:
    return {token.lower() for token in WORD_RE.findall(text)}


def count_words(text: str) -> int:
    return len(WORD_RE.findall(text))


def parse_skill(path: Path) -> Skill:
    raw = path.read_text(encoding="utf-8")
    if not raw.startswith("---"):
        raise ValueError(f"{path} is missing YAML frontmatter")

    _, frontmatter, body = raw.split("---", maxsplit=2)
    payload = yaml.safe_load(frontmatter) or {}
    name = payload.get("name")
    description = payload.get("description")
    if not name or not description:
        raise ValueError(f"{path} must define name and description")

    tools = payload.get("tools", [])
    if isinstance(tools, str):
        tools = [part.strip() for part in tools.split(",") if part.strip()]

    return Skill(
        name=name,
        description=description,
        body=body.strip(),
        path=path,
        tools=tools,
    )


def load_skills(skill_dir: Path) -> list[Skill]:
    skills: list[Skill] = []
    if not skill_dir.exists():
        return skills
    for path in sorted(skill_dir.glob("*/SKILL.md")):
        skills.append(parse_skill(path))
    return skills


def heuristic_score(query: str, skill: Skill) -> float:
    query_tokens = tokenize(query)
    skill_tokens = tokenize(f"{skill.name} {skill.description} {skill.body}")
    if not query_tokens or not skill_tokens:
        return 0.0
    overlap = len(query_tokens & skill_tokens)
    density = overlap / max(len(query_tokens), 1)
    name_bonus = 0.4 if any(token in skill.name for token in query_tokens) else 0.0
    return density + name_bonus


def compute_idf(skills: list[Skill]) -> dict[str, float]:
    """Compute smooth IDF weights (sklearn convention) across the skill corpus."""
    N = len(skills)
    df: dict[str, int] = {}
    for skill in skills:
        doc_tokens = tokenize(f"{skill.name} {skill.description} {skill.body}")
        for token in doc_tokens:
            df[token] = df.get(token, 0) + 1
    return {token: math.log((1 + N) / (1 + count)) + 1 for token, count in df.items()}


def tfidf_score(query: str, skill: Skill, idf: dict[str, float]) -> float:
    """Score a skill against a query using TF-IDF dot product similarity."""
    query_tokens = tokenize(query)
    skill_text = f"{skill.name} {skill.description} {skill.body}"
    tf: dict[str, float] = {}
    for token in WORD_RE.findall(skill_text.lower()):
        tf[token] = tf.get(token, 0.0) + 1.0
    score = sum(tf.get(token, 0.0) * idf.get(token, 1.0) for token in query_tokens)
    name_bonus = 0.4 if any(token in skill.name for token in query_tokens) else 0.0
    return score + name_bonus


def select_skills(
    query: str,
    skills: list[Skill],
    strategy: str = "heuristic",
    top_k: int = 2,
) -> list[Skill]:
    if strategy not in ("heuristic", "tfidf"):
        raise ValueError(f"Unsupported skill selector: {strategy}")

    idf = compute_idf(skills) if strategy == "tfidf" else {}

    ranked: list[Skill] = []
    for skill in skills:
        raw_score = tfidf_score(query, skill, idf) if strategy == "tfidf" else heuristic_score(query, skill)
        scored = Skill(
            name=skill.name,
            description=skill.description,
            body=skill.body,
            path=skill.path,
            tools=list(skill.tools),
            score=raw_score,
        )
        ranked.append(scored)

    ranked.sort(key=lambda item: item.score, reverse=True)
    return [skill for skill in ranked[:top_k] if skill.score > 0]


def lint_skill(path: Path, max_words: int = 220) -> dict[str, object]:
    issues: list[str] = []
    skill = parse_skill(path)
    word_count = count_words(skill.body)

    if word_count > max_words:
        issues.append(f"Body is {word_count} words; target is <= {max_words}.")
    if len(skill.description.split()) < 6:
        issues.append("Description is too terse to trigger reliably.")
    if skill.body.count("\n- ") == 0:
        issues.append("Consider explicit bullet rules for fragile behavior.")
    if "Use " not in skill.description and "use " not in skill.description:
        issues.append("Description should describe when the skill should be used.")

    return {
        "path": str(path),
        "name": skill.name,
        "description": skill.description,
        "word_count": word_count,
        "issue_count": len(issues),
        "issues": issues,
    }
