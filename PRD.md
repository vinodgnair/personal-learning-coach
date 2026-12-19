# Personal Learning & Interview Coach — Product requirements
Version 1.0 | Initial curriculum: AI Solutions Architect / Consultant

## Purpose
Build a local-first, voice-first learning application for a senior architect preparing for interviews over seven days, two hours per day. Optimize independent recall, conceptual understanding, systems thinking, transfer to unfamiliar scenarios and effective spoken communication. Reuse the application for other curricula without code changes.

## Scope and priorities
P0 (first usable release): curriculum import, diagnostic placement, one-question-at-a-time tutoring, progressive hints, independent mastery evidence, review scheduling, local LLM integration, microphone recording/playback, editable offline transcripts, basic audio metrics, interview mode, persistence and export/delete. P1: attempt comparison, timestamp annotations, skill graph visualization, local TTS, richer acoustic metrics. P2: LAN access, additional curricula and advanced reporting. No cloud services, vector database, agent framework or mandatory account in P0.

## User journeys
1. Setup: select curriculum, configure local model endpoint and transcription model, test microphone and services. Show actionable errors and allow text-only fallback. Optionally import resume as plain text or Markdown; user confirms factual claims. Never invent experience.
2. Diagnostic: sample 3–5 easy-to-hard questions per active branch without hints or teaching, one question per turn. Permit skip or 'I don't know'. Probe uncertain reasoning without supplying answers. Record baseline evidence and select next skills by gaps and prerequisites. Timebox diagnostic to 60 minutes; untested skills remain unassessed.
3. Learn: attempt independently, receive a targeted probe or hint, retry, request explanation if needed, then solve a fresh transfer question. Show one question and at most two actionable feedback points. Allow skip, direct explanation and session exit.
4. Recall: present due skills without hints, vary scenarios, update evidence and next review date. Do not show previous answers before attempt.
5. Interview: choose resume defence, architecture scenario or customer discovery. No hints or live corrective cues. Follow-up questions may challenge assumptions. Feedback after question or whole session (user setting). Score content separately from delivery.
6. Voice practice: read aloud, explain familiar topic, speak impromptu, answer interview question, replay and annotate. Record comfort before/after on optional 1–5 scale. Compare attempts without ranking against other speakers.
7. Dashboard: show assessed/unassessed skills, evidence, due reviews, misconceptions, time used, speech trends and next recommended action. Resume unfinished session.

## Daily plan (120 minutes)
20 min spaced recall; 35 min Socratic learning; 30 min applied systems thinking; 25 min spoken practice; 10 min reflection. Day 1 overrides: 60 min diagnostic, 25 min resume narrative, 25 min spoken practice, 10 min reflection. Day 7: 20 min recall, 60 min independent mock interview, 25 min targeted practice, 15 min readiness review. Curriculum priorities are adaptive, not mandatory completion targets.

## UX requirements
Desktop-first responsive single-page UI; keyboard accessible; readable contrast; no mandatory audio. Screens: setup, dashboard, session, attempt review, skill detail, settings. Session shows question, mode, timer, record/stop, playback, transcript editor, submit, hint (learning only), skip and exit. Do not auto-submit recording or interrupt speech. Save original and corrected transcript separately. Show analysis progress and retry/cancel. Feedback includes evidence from answer, misconception, next action, and optional model explanation. Interview feedback can be deferred until session end. User can override mistaken evaluations with a note; preserve audit history.

## Speech and privacy
Measure duration, approximate speech/silence intervals, relative volume, transcript-based words/minute and fillers; label estimates and transcription omissions. Do not infer confidence, intelligence, clinical stuttering severity or emotional state from audio. Manual timestamp annotations and optional comfort rating support reflection. No penalty to technical mastery for accent, pauses or disfluency. Speech coaching is not clinical assessment or treatment. Keep recordings local; explicit recording consent, delete individual attempts or all data, export JSON and audio on request. No telemetry or remote calls by default.

## Acceptance criteria
- Complete diagnostic, tutoring, recall and interview journeys with text or voice; resume after restart.
- Assisted answers cannot promote confirmed mastery; every promotion needs two independent checks including delayed unprompted recall; new scenario evidence required for levels 4–5.
- Offline after initial installation/model downloads; network disabled except configured local endpoint.
- Recording works on localhost in supported desktop browser; microphone denial has clear fallback.
- Failed transcription or LLM request never loses recording or answer; retry does not duplicate evidence.
- Export contains curriculum version, attempts, assessments and review schedule; deletion removes corresponding audio and records.
- No fabricated resume claims; unknown facts flagged for confirmation.
- User can complete a session without seeing numerical speech scores.

## Success measures
Independent recall on delayed novel questions; proportion of priority skills with evidence at target level; quality of architectural trade-off reasoning; self-rated speaking comfort and clarity; ability to complete an uninterrupted interview. Scores are coaching estimates, not validated hiring predictions.

## Version 2 functional requirements
Support explicit tutoring intent and ordinary quick explanations separately. Present a two-level curriculum tree, provisional diagnostic placement and learner override. Show progress after each level change. Provide harder/easier, just tell me, save state and resume controls. Keep technical mastery separate from expression and speech delivery. Provide timeboxed interview preparation and mastery-course modes. A mastery course requires target levels plus a mixed final assessment covering every required skill and an integrative problem; seven-day completion produces a readiness report instead. Support actual artifact submission for practical exercises (text/code/diagram description); evaluation must identify limitations and never claim execution unless verified. Apply the v2 tutor policy and architecture acceptance tests.
