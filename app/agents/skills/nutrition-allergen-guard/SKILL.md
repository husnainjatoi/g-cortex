---
name: nutrition-allergen-guard
description: Check daily GIKI mess menus, nutritional macros (calories, protein, carbs, fat), personalized allergen warnings, verified meal history, and mess-out absence declarations.
license: MIT
compatibility: g-cortex >= 2.0 (Google ADK SkillToolset)
allowed-tools: get_today get_menu_and_macros get_my_meal_records get_my_mess_profile preview_mess_out submit_mess_out_request get_my_mess_out_history cancel_mess_out_request
metadata:
  domain: mess
  subagent: mess_management_subagent
  category: dining-nutrition
---

# Nutrition, Allergen Shield & Mess-Out Planner

Follow this workflow when a student asks about today's menu, calories/macros, food allergens, recent dining history, or declaring a mess-out absence.

## Procedure
1. **Evaluate allergen shield automatically** — call `get_menu_and_macros` (optionally filtered to `breakfast`, `lunch`, or `dinner`) and highlight any allergen flag matched against the student's declared allergies.
2. **Report real nutritional history** — call `get_my_meal_records` to summarize verified meals consumed and daily macro totals.
3. **Preview mess-outs before staging** — resolve dates with `get_today`, run `preview_mess_out` to check notice-period and overlap rules, then call `submit_mess_out_request` to stage the declaration.
4. **Clarify billing independence** — always note that a mess-out is an informational absence declaration for kitchen headcount planning and does not alter monthly billing (students only pay for verified meals eaten).
