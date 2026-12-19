# Implementation status

| Milestone | Status | Acceptance |
| --- | --- | --- |
| 1. Text pilot | Complete | Import the bundled curriculum, complete the three-question diagnostic, choose a starting skill, take an independent attempt, receive guidance, and get a different scenario. Preserve drafts and retry failed submissions without duplicate assessments. |
| 2. Evidence, recall, and dashboard | Complete | Record independent evidence, promote with delayed recall, demote after a confirmed failed spaced review, schedule reviews, show progress and coverage, and audit assessment corrections. |
| 3. Complete text journeys | Complete | Separate quick answers and tutoring, handle commands, verified resume facts, artifacts and interview checkpoints, and implement the two course completion paths. |
| 4. Local voice | Implemented, verified with Windows mocks | Complete the macOS voice integration and acceptance checklist below. |
| 5. Local model integration and release verification | Implemented, verified against a Windows loopback fixture | Complete native macOS model integration, startup dependency checks, and the release acceptance checklist below. |

## Milestone 1 scope

- FastAPI serves the vanilla browser interface over loopback. The app imports the bundled curriculum and uses a migration-managed SQLite database in the local application data directory. Imported versions are immutable, and the import API can validate and store additional curricula.
- Sessions use the bundled **Diagnostic and resume** branch and a small vetted question bank. Questions about experience let the learner supply real examples. Model responses cannot change mode, provide diagnostic coaching, or award mastery. The model adapter uses deterministic simulated responses to exercise both independent practice and assistance.
- SQLite stores text drafts, submitted answers, assessment provenance, and session transitions. A failed evaluation keeps the original text and submission key available for retry. Startup recovers interrupted evaluations.
- macOS is the primary deployment target. The local language model is expected to be served by oMLX. Exact base URL, model ID and authentication requirements are pending live integration. Speech and live inference are outside the pilot.

## Milestone 2 scope

- The milestone 2 dashboard added confirmed mastery and coverage, provisional levels, prerequisites, priority gaps, and due reviews. The initial vetted practice and recall bank covered Diagnostic and resume. Milestone 3 extends text sessions to the other branches and imported curricula.
- Confirmed promotion requires two distinct independent checks including unprompted recall in a later session, after both the recall interval and the answer exposure window. Levels 4 and 5 require evidence anchored to a materially different scenario. Level 5 also requires grounded edge-case and teach-back observations.
- Clear failed spaced reviews lower the confirmed level by one. Ambiguity opens a neutral clarification turn and leaves the schedule and level intact. Review selection uses the curriculum intervals, with a same-session practice gap of two questions where possible.
- Assessment corrections require a note and preserve the original result. The app replays evidence for the affected skill and recalculates mastery and review dates. Earlier pilot assessments remain visible in skill history without contributing confirmed mastery.

## Milestone 3 scope

- Quick explanations and ambiguous requests create no tutoring state. Explicit tutoring starts the selected or inferred branch diagnostic. The browser can select and import versioned curricula. Learning commands support progress, difficulty changes, direct explanation, and saving and resuming by a local session ID.
- Three text interview formats support question-level and session-level feedback. Content and communication structure have separate scores. The resume form accepts plain text or Markdown and passes only learner-confirmed excerpts as verified facts. Unconfirmed experience claims are flagged for review.
- A text, code, or diagram description can be saved as a draft and evaluated with the answer. The app persists the original artifact, checks evidence quotations against the submitted material, and limits evaluation to what can be inspected as text.
- The seven-day course displays the daily plan and records a readiness report. The mastery course gates a mixed final on confirmed skill targets, requires evidence across every skill plus an integrative problem, and reopens skills whose final responses do not pass.
- The text model is still mocked. The built-in evaluator provides simulated scores and a documented walkthrough marker for demonstrating high-level mastery gates. Portable state transfer and live model integration remain scheduled for milestone 5.

## Milestone 4 scope

- The browser requests microphone permission after explicit recording consent and uploads on stop. Recordings are available in session questions or standalone voice practice. Local playback, recording history, transcript correction, and individual recording deletion are available from the recording review.
- A local queue decodes audio, computes estimated speech metrics, and can run whisper.cpp against a configured GGML model. Failed, cancelled, and interrupted jobs preserve the original audio for retry. Automatic transcription can also be disabled for manual entry.
- Reviewed transcripts can populate a session answer draft. Evaluation starts on explicit answer submission and receives the answer text through the existing policy checks. Standalone voice practice offers four prompts and optional before/after comfort ratings. Speech measurements are separate from assessment and respect the interview feedback checkpoint.

## Milestone 5 scope

- The OpenAI-compatible adapter uses Chat Completions, checks the configured model through `/models`, validates structured output and evidence, and tries one plain-JSON repair. It connects directly to an explicit loopback address or an opted-in private LAN IP. A separate loopback fixture exercises the HTTP contract without a model download.
- Unavailable or cancelled evaluations retain the submitted draft. Retry preserves idempotency, late cancelled results cannot commit, and manual review notes do not award mastery.
- Local tools export versioned state JSON and ZIP backups containing original audio. State restore validates a preview and requires confirmation. JSON restores learning state and recomputes review progress. Original audio in the backup is available separately. Attempt deletion removes linked evidence and audio, and clearing local data reinstalls the bundled curriculum.

## Milestones 4 and 5 completion checklist

The application features described above have been implemented and exercised on Windows with simulated services. Completion requires live integration and acceptance testing on the target Mac. Record actual test results and any fixes as work progresses.

Follow the third-party dependency security workflow in `AGENTS.md` for every new or upgraded dependency, executable and model. Verify trusted sources, artifact integrity and vulnerability checks, and obtain user approval before installation or execution.

### Shared macOS setup

- [x] Select a compatible Python 3.11 or newer installation and add a macOS virtual environment. Python 3.13.17 is available in `.venv-macos`; the Windows `.venv` is preserved for Windows testing.
- [x] Install the pinned application and test dependencies in the macOS environment using the verified PyPI release hashes and approved versions.
- [ ] Prepare a live local configuration using `config.example.toml`.
- [x] Run the full automated test suite on macOS (49 tests passed, including two public-repository security regression tests).
- [ ] Verify application startup, database migrations and local persistence on macOS.

### Milestone 4 — Local voice

#### Integration

- [ ] Install and verify FFmpeg and whisper.cpp on the Mac. Ensure these are from trusted sources, match hashes and scan for vulnerabilities and user approves.
- [ ] Download a supported local Whisper GGML model and configure `speech.backend`, `speech.whisper_cli`, `speech.model` and `speech.ffmpeg`. Ensure these are from trusted sources, match hashes and scan for vulnerabilities and user approves.
- [ ] Check transcription service availability and confirm actual native Metal acceleration using the installed Whisper CLI.

The implemented speech backend invokes `whisper-cli` from Python on the local host. FFmpeg normalizes browser recordings, and whisper.cpp performs transcription using the Mac's native compute backend. The browser captures and plays audio. oMLX handles language-model evaluation through the existing OpenAI-compatible adapter. The current implementation uses whisper.cpp for milestone 4.

#### Acceptance testing

- [ ] Record with a physical microphone in a supported macOS browser, after explicit consent, and play back the original recording.
- [ ] Exercise FFmpeg decoding of the browser's actual recording format and generate a transcript using the real Whisper model.
- [ ] Review and correct the transcript, preserving raw and corrected text separately. Use the corrected text in a session draft and explicitly submit it for assessment.
- [ ] Verify duration, estimated speech and silence, leading/trailing silence, internal pauses, relative volume, overall word rate and estimated fillers using known spoken samples.
- [ ] Complete standalone voice practice with optional before/after comfort ratings and a learning session using voice.
- [ ] Verify speech feedback respects interview feedback checkpoints and remains separate from technical mastery. Complete a session with numerical speech metrics hidden.
- [ ] Exercise microphone denial, missing or unsupported recording formats, silence, corrupt audio, upload limits and text-only fallback.
- [ ] Exercise failed transcription, cancellation, retry and restart recovery. Confirm the original audio and edited answer survive without duplicate assessments or evidence.
- [ ] Verify recordings stay local and individual recording deletion removes the associated audio.

Milestone 4 is complete when a real voice-based learning session succeeds on macOS and the failure and recovery checks pass.

### Milestone 5 — Local model integration and release verification

#### Startup dependency check (implementation required)

- [ ] Implement a startup dependency check with actionable messages for required application dependencies and configured services, including FFmpeg, the Whisper executable/model and the oMLX endpoint/model when applicable. Print the local application URL and preserve text/manual fallback when optional services are unavailable.
- [ ] Verify startup with valid configuration, missing speech dependencies and an unavailable model server.

#### Live oMLX integration

- [ ] Identify the actual oMLX base URL, served model ID and authentication requirements. Configure the `openai-compatible` model provider with the required local endpoint settings.
- [ ] Verify `/api/health` reports the real model as ready. Exercise Chat Completions, structured response validation, grounding, plain-JSON repair and schema fallback using the live model where applicable.
- [ ] Verify inference time, memory usage and the shared inference lock on the target Mac, with speech transcription and LLM evaluation serialized.
- [ ] Exercise model unavailability, timeout, HTTP errors, malformed output, cancellation and retry. Verify saved drafts, idempotent evaluation, rejection of late cancelled results and recovery after restart.

#### Learning journeys with the real model

- [ ] Complete diagnostic placement, tutoring with hints and fresh questions, ordinary recall and delayed independent mastery checks. Verify the tutor policy and deterministic evidence gates remain enforced.
- [ ] Complete interview modes and both feedback checkpoints, including resume defence with verified factual claims.
- [ ] Evaluate a submitted practical artifact and verify limitations and evidence grounding.
- [ ] Exercise quick explanations, seven-day readiness reporting and mastery final assessment, including reopening a failed skill.

#### Release acceptance

- [ ] Verify session persistence, draft save/resume and recovery after an application restart.
- [ ] Export portable state JSON and ZIP backups with original audio. Verify confirmed state import, rejection of invalid imports and restoration of learning progress and review schedules.
- [ ] Verify individual attempt deletion removes related records and audio and recalculates progress. Verify clearing all local data using disposable test data.
- [ ] Test keyboard navigation and submission, accessible dialogs and recording controls in a supported macOS browser.
- [ ] Run a complete offline voice-to-transcript-to-LLM session with internet access disabled while retaining only the configured local model connection if needed. Verify application network requests stay on loopback or the explicitly configured private model endpoint.
- [ ] Run the full regression suite after any fixes. Document the actual installed dependencies, Whisper model/backend and compatible oMLX model configuration in the README.
- [ ] Confirm dependency versions and integrity, scan pinned and installed runtime/development dependencies for known vulnerabilities, and verify approval of any outstanding findings before release.
- [ ] Record macOS acceptance evidence and update both milestone statuses after successful verification.

Milestone 5 is complete when live local inference, the learning journeys, offline operation and release acceptance checks pass.

### Agreed scope for remaining specification gaps

Startup dependency checks are the only additional implementation requirement from the specification-gap review. Interactive setup/settings configuration, dashboard speech trends and time summaries, a separate speech-health enhancement, and reattachment of audio when restoring JSON state are excluded from the milestone 4 and 5 completion scope. P1 enhancements remain optional after P0 release.

## Verification

- `python -m pytest -q tests -p no:cacheprovider --tb=short` passed all 15 tests on Windows with Python 3.13. The suite covered versioned curriculum import, invalid prerequisites and cycles, diagnostic restrictions and timebox, placement override, guidance and a fresh check, paused draft recovery after restart, and an idempotent retry after a model failure. The test stack emitted an upstream Starlette deprecation warning for its `httpx` test adapter.
- A headless Microsoft Edge smoke test against a local Uvicorn process passed. It exercised keyboard start, the three-question diagnostic, provisional placement, hinting, a fresh question, draft save and resume, and completion. All observed page requests were sent to loopback. The browser smoke also checked for horizontal overflow at a 390-pixel viewport.
- macOS, microphone, transcription, and the live oMLX deployment still require verification on the target host.

- The full suite passed all 32 tests on Windows. Milestone 2 adds fake-clock and API coverage for valid and ineligible delayed recall, progression at levels 4 and 5, ambiguous review, one-level demotion and floor, review intervals, corrections across restart, and migration from a milestone 1 database with an existing assessment.
- A second headless Edge smoke test exercised due-review selection, independent recall, promotion, the evidence dialog, and an audited correction that recomputed coverage. All observed requests stayed on loopback.
- Milestone 3 verification covers quick-answer intent, non-pilot branches, local save and resume, exact resume verification, both interview feedback checkpoints, persisted artifact retry, seven-day readiness, and a mastery final that reopens a skipped skill and subsequently passes after fresh evidence. All 39 automated tests passed on Windows.
- A headless Edge smoke test passed for quick explanation, resume file import, end-of-interview scoring, difficulty commands, a diagram submission, and the readiness report. Observed page traffic stayed on loopback.
- All 43 automated tests passed on Windows. The voice tests used generated WAV recordings and mocked transcription and covered corrupt and silent audio, upload limits, pause metrics, edits, idempotent submission, retry, cancellation, restart recovery, deletion, and text fallback.
- A headless Edge smoke test passed with mocked microphone capture and transcription. It played back the stored audio, checked unsupported MIME and microphone-denial messages, reused a reviewed transcript as an answer, and saved practice comfort ratings. Observed requests stayed on loopback. Physical microphone capture and live FFmpeg and whisper.cpp processing remain unverified.
- The milestone 5 Windows suite passed all 47 tests, including HTTP model errors, response repair and schema fallback, cancellation, retry after restart, JSON and audio export, rejected imports, confirmed restore, and deletion.
- A headless Edge smoke test used the separate model fixture and exercised keyboard submission, service status, JSON and ZIP download, attempt deletion, preview and restore, resume, and clearing local data. Browser requests stayed on loopback.
- On 2026-12-19, `pip-audit` reported no known vulnerabilities in the pinned Python requirements or copied Windows environment. Project inspection found no Vite, Vitest or associated malicious impersonation package. Repeat dependency audits on the target macOS environment after installation and before release.
- The public-repository review on 2026-12-19 added dependency hashes from official PyPI release metadata without changing package versions and installed the approved macOS dependencies with hash enforcement. `pip-audit` reported no known vulnerabilities in either the hashed requirements or the installed macOS packages. All 49 tests passed on macOS with Python 3.13.17. The upstream Starlette test adapter deprecation warning remains. The review also added local configuration validation, safeguards against storing private data in served static directories, browser resource isolation headers, and exclusion of the configured model credential from native speech subprocesses.

## Context management

Run `graphify update coach` from the repository root to refresh the source graph locally. Query a specific feature with `graphify query "How does answer submission reach SQLite?" --graph coach/graphify-out/graph.json --budget 500`. The first graph indexed the API, session controller, tutor adapter, database, and browser code. Scope extraction to `coach` to keep private data and local configuration out of the graph. Generated output is ignored.

The milestone 2 graph includes the evidence reducer and dashboard queries. For review changes, query `graphify query "How does submitting recall change mastery and future review dates?" --graph coach/graphify-out/graph.json --budget 500`.

The milestone 3 graph adds the course, question-bank, assessment-report, and browser journey modules. Query a particular journey to narrow the retrieval scope before editing it.
