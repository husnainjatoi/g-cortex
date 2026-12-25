"""Agent Skills loader and Google ADK SkillToolset registry for G-Cortex.

Skills live as Agent Skills specification packages (`app/agents/skills/<skill-name>/SKILL.md`
with optional `references/` documents). Each specialized subagent receives a scoped Google ADK
`SkillToolset` exposing `list_skills`, `load_skill`, and `load_skill_resource` alongside its
controlled domain tools.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

import yaml

logger = logging.getLogger("g_cortex.skills")

SKILLS_DIR = Path(__file__).resolve().parent / "skills"

try:
    from google.adk.skills import load_skills_from_dir as _adk_load_skills
    from google.adk.tools.skill_toolset import SkillToolset as _ADKSkillToolset
except ImportError:  # pragma: no cover
    _adk_load_skills = None
    _ADKSkillToolset = None


@dataclass(frozen=True)
class SkillSummary:
    name: str
    description: str
    domain: str
    subagent: str
    category: str
    license: Optional[str]
    compatibility: Optional[str]
    allowed_tools: list[str]
    references: list[str]
    instructions: str
    path: str

    def to_dict(self, include_instructions: bool = False) -> dict[str, Any]:
        out = {
            "name": self.name,
            "description": self.description,
            "domain": self.domain,
            "subagent": self.subagent,
            "category": self.category,
            "license": self.license,
            "compatibility": self.compatibility,
            "allowed_tools": list(self.allowed_tools),
            "references": list(self.references),
        }
        if include_instructions:
            out["instructions"] = self.instructions
        return out


def _parse_skill_md(skill_dir: Path) -> SkillSummary:
    raw = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    frontmatter: dict[str, Any] = {}
    body = raw
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) == 3:
            frontmatter = yaml.safe_load(parts[1]) or {}
            body = parts[2].strip()
    meta = frontmatter.get("metadata") or {}
    allowed_raw = frontmatter.get("allowed-tools") or frontmatter.get("allowed_tools") or ""
    allowed = [t.strip() for t in str(allowed_raw).split() if t.strip()]
    ref_dir = skill_dir / "references"
    refs = sorted(p.name for p in ref_dir.iterdir() if p.is_file()) if ref_dir.is_dir() else []
    return SkillSummary(
        name=str(frontmatter.get("name") or skill_dir.name),
        description=str(frontmatter.get("description") or "").strip(),
        domain=str(meta.get("domain") or "general"),
        subagent=str(meta.get("subagent") or "central_orchestrator"),
        category=str(meta.get("category") or "workflow"),
        license=frontmatter.get("license"),
        compatibility=frontmatter.get("compatibility"),
        allowed_tools=allowed,
        references=refs,
        instructions=body,
        path=str(skill_dir),
    )


@lru_cache(maxsize=1)
def load_adk_skills() -> tuple[Any, ...]:
    """Load validated Google ADK Skill objects from `app/agents/skills`."""
    if _adk_load_skills is None or not SKILLS_DIR.is_dir():
        return ()
    return tuple(_adk_load_skills(SKILLS_DIR))


@lru_cache(maxsize=1)
def load_skill_summaries() -> tuple[SkillSummary, ...]:
    """Load structured summaries of all Agent Skills in `app/agents/skills`."""
    if not SKILLS_DIR.is_dir():
        return ()
    items: list[SkillSummary] = []
    for subdir in sorted(SKILLS_DIR.iterdir()):
        if subdir.is_dir() and (subdir / "SKILL.md").is_file():
            items.append(_parse_skill_md(subdir))
    return tuple(items)


def list_skills(subagent: Optional[str] = None, domain: Optional[str] = None,
                include_instructions: bool = False) -> list[dict[str, Any]]:
    """Return serializable skill catalog entries, optionally filtered by subagent or domain."""
    rows = load_skill_summaries()
    if subagent:
        rows = tuple(s for s in rows if s.subagent == subagent)
    if domain:
        rows = tuple(s for s in rows if s.domain == domain)
    return [s.to_dict(include_instructions=include_instructions) for s in rows]


def get_skill(name: str) -> Optional[dict[str, Any]]:
    """Return a single skill with its full SKILL.md instructions and reference contents."""
    target = (name or "").strip().lower()
    for s in load_skill_summaries():
        if s.name.lower() == target:
            data = s.to_dict(include_instructions=True)
            ref_contents: dict[str, str] = {}
            ref_dir = Path(s.path) / "references"
            for fname in s.references:
                p = ref_dir / fname
                if p.is_file():
                    ref_contents[fname] = p.read_text(encoding="utf-8")
            data["reference_contents"] = ref_contents
            return data
    return None


def build_skill_toolset(subagent_name: Optional[str] = None):
    """Return a Google ADK `SkillToolset` scoped to `subagent_name` (or all skills if omitted)."""
    if _ADKSkillToolset is None:
        return None
    adk_skills = list(load_adk_skills())
    if subagent_name:
        adk_skills = [
            sk for sk in adk_skills
            if (sk.frontmatter.metadata or {}).get("subagent") == subagent_name
        ]
    if not adk_skills:
        return None
    return _ADKSkillToolset(skills=adk_skills)


def attach_skills(tools: list[Any], subagent_name: str) -> list[Any]:
    """Return a tool list combining a subagent's domain tools with its ADK SkillToolset."""
    ts = build_skill_toolset(subagent_name)
    return [*tools, ts] if ts is not None else list(tools)
