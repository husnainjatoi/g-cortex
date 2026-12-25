"""Tests for G-Cortex Agent Skills (`app/agents/skills/` and Google ADK SkillToolset)."""
from google.adk.tools.skill_toolset import SkillToolset

from app.agents import skills_registry
from app.agents.course_management_agent.agent import course_management_subagent
from app.agents.mess_management_agent.agent import mess_management_subagent
from app.agents.requisition_management_agent.agent import requisition_management_subagent


EXPECTED_SKILLS = {
    "course-registration-planner": "course_management_subagent",
    "ask-giki-policy-advisor": "course_management_subagent",
    "mess-billing-advisor": "mess_management_subagent",
    "nutrition-allergen-guard": "mess_management_subagent",
    "campus-event-requisition": "requisition_management_subagent",
    "lab-equipment-and-sports-booking": "requisition_management_subagent",
}


def test_adk_loads_all_skills_and_validates_frontmatter():
    adk_skills = skills_registry.load_adk_skills()
    names = {s.name for s in adk_skills}
    assert names == set(EXPECTED_SKILLS)
    for sk in adk_skills:
        assert sk.frontmatter.description
        assert sk.instructions


def test_skill_summaries_and_references():
    rows = skills_registry.list_skills()
    assert len(rows) == len(EXPECTED_SKILLS)
    by_name = {r["name"]: r for r in rows}
    for name, subagent in EXPECTED_SKILLS.items():
        assert by_name[name]["subagent"] == subagent
        assert by_name[name]["allowed_tools"]

    planner = skills_registry.get_skill("course-registration-planner")
    assert planner is not None
    assert "credit-limits.md" in planner["references"]
    assert "Prerequisite DAG" in planner["reference_contents"]["credit-limits.md"]
    assert skills_registry.get_skill("does-not-exist") is None


def test_each_subagent_receives_scoped_skill_toolset():
    agents = {
        "course_management_subagent": course_management_subagent,
        "mess_management_subagent": mess_management_subagent,
        "requisition_management_subagent": requisition_management_subagent,
    }
    for name, agent in agents.items():
        toolsets = [t for t in agent.tools if isinstance(t, SkillToolset)]
        assert len(toolsets) == 1, f"{name} should have one SkillToolset"
        attached_names = {s.name for s in toolsets[0].skills}
        expected_for_agent = {k for k, v in EXPECTED_SKILLS.items() if v == name}
        assert attached_names == expected_for_agent
