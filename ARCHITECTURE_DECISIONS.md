# Architecture decision log

## 001 · Apply the v2 tutor policy in the session controller

**Status** Accepted with the implementation plan.

Application code owns transitions and the provenance of evidence. The evaluator proposes observations. Use the v2 independence anchors and skill-specific curriculum criteria together. Store provisional placement separately from confirmed mastery. For confirmed promotion, require two qualifying independent checks at the candidate level, with the delayed check in a later session at least 24 hours after substantive answer exposure or the first qualifying check, whichever is later. Require fresh evidence after demotion. Milestone 2 implements these confirmed-mastery rules.

## 002 · Keep the pilot narrow and reproducible

**Status** Implemented for milestone 1.

The initial session covers the bundled Diagnostic and resume branch. Use three vetted diagnostic prompts and a small bank of practice variants. Avoid assuming any specific previous employer, product, or project. The pilot applies the lower specified explanation threshold of two failed attempts while a fresh question is available. The last bank item closes the learning path. Additional branches and production question generation require later milestones.

Persist submitted text before evaluation. Use the single-process pilot evaluator synchronously and commit its assessment, attempt status, and resulting transition together. Durable long-running jobs are deferred to the speech and live-model work.

## 003 · Separate the app listener from the model endpoint

**Status** Deployment direction agreed. Live adapter pending.

The app binds to loopback, with same-origin browser writes. The primary target is macOS. The expected model runs on a private LAN via oMLX, so the configuration provides a separate opt-in for that connection. Keep the base URL, exact model identifier, optional credential environment variable, timeout, and inference parameters configurable. The live-model milestone verifies the specific deployment. The pilot uses the mock provider and makes no model requests.

## 004 · Keep private data out of the source tree and development graph

**Status** Implemented for milestone 1.

Default the database to the operating system's local application data directory. Keep schema changes in numbered migrations and bind skill identifiers to the imported curriculum version. Use Graphify for local source navigation and keep its generated output, personal data, and local credentials separate from application source.

## 005 · Rebuild skill state from evidence and corrections

**Status** Implemented for milestone 2.

Commit the assessment, evidence record, and skill state in one SQLite transaction. Keep the original assessment and append human corrections with a reason and optional quote from the answer. Replay the effective assessment history for that skill after a correction. The correction can change the assessed result and level while the original timing, assistance, scenario, and observed transfer and teach-back facts continue to govern eligibility.

Bind each review to the assessment that scheduled it, and capture the prompt issue time and latest recorded substantive answer exposure. A review that refers to an obsolete schedule cannot demote mastery. Keep the milestone 1 assessments available for audit and use legacy diagnostic results as provisional context.

## 006 · Schedule practice and select recall from the local question bank

**Status** Implemented for milestone 2.

Materialize the next review date for each skill. For incorrect work, make practice eligible after two other questions in the same session or after leaving that session. For each due skill, reuse an unfinished review for the same schedule and prefer unseen scenarios at or above the relevant level. When the suitable bank is exhausted, use the least recently offered question for retention practice. Previously seen scenarios cannot supply a new independent promotion check. The Diagnostic and resume branch uses a finite vetted bank until generated questions are introduced.

## 007 · Separate learning evidence from independent assessments

**Status** Implemented for milestone 3.

Reuse session, question, and attempt persistence for interviews and mastery finals. The controller disallows assistance in either assessment. Question-level interview feedback is visible after submission. Deferred feedback and scores are available at the session checkpoint. Course final results gate completion and reopen affected skills for a fresh independent check. Interviews and final assessments leave the ordinary mastery evidence timeline unchanged.

## 008 · Keep factual and practical submissions grounded in learner data

**Status** Implemented for milestone 3.

Store resume text locally and pass a bounded set of learner-confirmed resume excerpts as verified facts during resume defence. Treat previous answers as unverified context. Store artifacts as text, use literal answer or artifact quotes for evidence, and generate the review limitations in application code. The application performs text inspection and records execution as unverified.

## 009 · Keep preparation and mastery completion distinct

**Status** Implemented for milestone 3.

Preparation uses the curriculum's day plan and produces a readiness report through the course deadline, or through an earlier explicit finish. Mastery uses the shared confirmed skill state and a separate mixed assessment. The mock question bank provides distinct scenario constraints for successive final attempts. Local save state uses a persisted session ID. Portable preview and import remain part of the release verification milestone.
