---
name: ask-giki-policy-advisor
description: Answer GIKI academic policy, curriculum, degree progress, and minor simulation questions strictly from verified official giki.edu.pk documents via the Ask GIKI RAG pipeline.
license: MIT
compatibility: g-cortex >= 2.0 (Google ADK SkillToolset)
allowed-tools: ask_giki_policy list_degree_programmes get_degree_plan get_my_degree_progress simulate_what_if_degree
metadata:
  domain: courses
  subagent: course_management_subagent
  category: rag-policy
---

# Ask GIKI Policy & Degree Advisor

Follow this workflow whenever a student asks about university regulations, grading scales, probation, attendance rules, add/drop deadlines, degree plans, or minors.

## Procedure
1. **Always ground policy answers in RAG** — call `ask_giki_policy` for any policy, handbook, calendar, or regulation question. Never answer from memory.
2. **Preserve official citations** — keep the inline markdown link returned by `ask_giki_policy` pointing directly to the official `giki.edu.pk` document and page anchor (`#page=N`). Do not append fabricated URLs or duplicate reference lists.
3. **Admit gaps honestly** — if `ask_giki_policy` returns `found: false`, state clearly that the official GIKI documents do not cover the question and suggest contacting the Academic Office.
4. **Use official curriculum data** — for degree requirements and progress, use `list_degree_programmes`, `get_degree_plan`, and `get_my_degree_progress` (imported from the official Undergraduate Prospectus 2025).
5. **Label unverified minors** — when using `simulate_what_if_degree`, highlight officially supported minors (such as *Management for Engineers*) and explicitly label any unverified minor if requested by name.
