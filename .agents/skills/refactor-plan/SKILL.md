---
name: refactor-plan
description: Diagnose and plan behavior-preserving refactorings in Narabi. Use when asked to investigate code smells, simplify a subsystem, or prepare a refactoring plan.
---

# Plan a Narabi refactor

Read the repository instructions and the existing tests for the entry point the user cares about. Follow the request's scope. For package-wide requests, use audit output to prioritize what to read and verify each finding in the source. See [the diagnosis checklist](references/diagnosis.md) for Narabi's boundaries and audit commands.

1. Establish a baseline with the relevant tests and static checks. Record existing failures, skips, and missing branch coverage. Report environment problems separately from code findings.
2. Trace each candidate through its callers and tests. Record the source location and the maintenance problem it causes. Confirm whether a proposed change preserves observable behavior. Record confirmed bugs with their trigger as follow-up issues.
3. Draft a plan using the [plan template](assets/plan.md). Save it as `REFACTOR.md` when the user requests a file and the session permits writes. Order changes by dependency and start with one reviewable change. Name the public entry point, the existing assertions, and any focused characterization tests needed before editing.
4. When implementation is requested, run those tests against the old behavior first. Apply one refactoring at a time. Re-run the same checks and review the diff before proceeding. Preserve the assertions that establish the baseline.
