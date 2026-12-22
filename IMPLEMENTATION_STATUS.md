# Implementation status

| Milestone | Status | Acceptance |
| --- | --- | --- |
| 1. Text pilot | Complete | Import the bundled curriculum, complete the three-question diagnostic, choose a starting skill, take an independent attempt, receive guidance, and get a different scenario. Preserve drafts and retry failed submissions without duplicate assessments. |
| 2. Evidence, recall, and dashboard | Complete | Record independent evidence, promote with delayed recall, demote after a confirmed failed spaced review, schedule reviews, show progress and coverage, and audit assessment corrections. |
| 3. Complete text journeys | Complete | Separate quick answers and tutoring, handle commands, verified resume facts, artifacts and interview checkpoints, and implement the two course completion paths. |
| 4. Local voice | Implemented, native macOS speech integration verified | Complete physical microphone and voice acceptance testing below. |
| 5. Local model integration and release verification | Implemented, fixture and macOS regression tests passed | Complete native macOS model integration, startup dependency checks, and the release acceptance checklist below. |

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
- [x] Prepare a live local configuration using `config.example.toml`. The ignored `coach.local.toml` uses port 8001 on this host because port 8000 was occupied, with real local speech transcription and the mock language-model evaluator pending milestone 5.
- [x] Run the full automated test suite on macOS (50 tests passed, including the canonical PCM security regression test).
- [x] Verify application startup, database migrations and local persistence on macOS. The configured application started on loopback, initialized the default macOS data directory, and verified all five migrations and SQLite integrity. An isolated HTTP test confirmed that a saved answer draft, transcript and original recording survived a real server restart.

### Milestone 4 — Local voice

#### Integration

- [x] Install and verify FFmpeg and whisper.cpp on the Mac. Both were built from approved SHA-256-verified source releases in the Git-ignored `local/native/` directory; applicable advisories and the accepted residual risks are recorded below.
- [x] Download a supported local Whisper GGML model and configure `speech.backend`, `speech.whisper_cli`, `speech.model` and `speech.ffmpeg`. The official English `base.en` model passed its published SHA-256 check, and the user approved the artifacts and restricted native builds.
- [x] Check transcription service availability and confirm actual native Metal acceleration using the installed Whisper CLI. The live health endpoint reported `stt: ready`, and Whisper used the Apple M5 Metal backend for the bundled 11-second sample. An AAC/M4A upload also passed through the actual FFmpeg and Whisper pipeline.

The implemented speech backend invokes `whisper-cli` from Python on the local host. FFmpeg normalizes browser recordings, and whisper.cpp performs transcription using the Mac's native compute backend. The browser captures and plays audio. oMLX handles language-model evaluation through the existing OpenAI-compatible adapter. The current implementation uses whisper.cpp for milestone 4.

#### Verified macOS native integration (2026-12-19)

The following downloaded artifacts matched the trusted SHA-256 values from Homebrew's source-release metadata, Kitware's published checksums and the Whisper model publisher. All were approved before download and build. CMake's executable also passed Apple's code-signing verification. The model is a GGML binary, used by the native CLI on the local host.

| Artifact | Official download | Verified SHA-256 |
| --- | --- | --- |
| FFmpeg 9.1 source | [FFmpeg release](https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz), [checksum metadata](https://formulae.brew.sh/api/formula/ffmpeg.json) | `1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433` |
| whisper.cpp 1.9.6 source | [upstream release](https://github.com/ggml-org/whisper.cpp/archive/refs/tags/v1.9.6.tar.gz), [checksum metadata](https://formulae.brew.sh/api/formula/whisper.cpp.json) | `7ab15dc88022d2425ad94dcffd8abbf1b6d7018089b4e48d6b40780738e0b445` |
| CMake 4.5.2 macOS universal | [Kitware release](https://github.com/Kitware/CMake/releases/download/v4.5.2/cmake-4.5.2-macos-universal.tar.gz), [checksums](https://github.com/Kitware/CMake/releases/download/v4.5.2/cmake-4.5.2-SHA-256.txt) | `55d0cc30ab949dfa074a84cce5b90b45554ed035e032cd6470bc8dae09e86778` |
| Whisper GGML `base.en` | [publisher model file and checksum](https://huggingface.co/ggerganov/whisper.cpp/blob/main/ggml-base.en.bin) | `a03779c86df3323075f5e796cb2ce5029f00ec8869eee3fdfb897afe36c6d002` |

The native builds use the Apple Command Line Tools compiler and system frameworks. FFmpeg was compiled with external dependency autodetection and networking disabled, and only the required audio input demuxers/decoders, PCM WAV output and required filters enabled. whisper.cpp was compiled with its bundled GGML 1.0.0 code, embedded Metal kernels, and the `whisper-cli` target only. Both executables are arm64 and link only to macOS system libraries/frameworks. No native HTTP transcription server was built.

The following build commands were exercised from the extracted, verified releases under `local/native/`. Recheck exact versions, integrity and advisories before reproducing them on another host.

```sh
cd local/native/ffmpeg-9.1
./configure --disable-everything --disable-autodetect --disable-network \
  --disable-doc --disable-debug --disable-ffplay --disable-ffprobe \
  --disable-avdevice --disable-shared --enable-static --enable-ffmpeg \
  --enable-avcodec --enable-avformat --enable-avfilter --enable-swresample \
  --enable-protocol=file --enable-demuxer=matroska,ogg,mov,wav \
  --enable-decoder=opus,vorbis,aac,alac,pcm_s16le,pcm_s16be,pcm_s24le,pcm_s24be,pcm_s32le,pcm_s32be,pcm_f32le,pcm_f64le,pcm_u8,pcm_s8,pcm_alaw,pcm_mulaw \
  --enable-parser=aac,opus,vorbis --enable-muxer=wav \
  --enable-encoder=pcm_s16le --enable-filter=aresample
make -j4 ffmpeg
cd ../../..

CMAKE=local/native/cmake-4.5.2-macos-universal/CMake.app/Contents/bin/cmake
"$CMAKE" -S local/native/whisper.cpp-1.9.6 \
  -B local/native/whisper.cpp-1.9.6/build -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_OSX_ARCHITECTURES=arm64 -DBUILD_SHARED_LIBS=OFF \
  -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_EXAMPLES=ON \
  -DWHISPER_BUILD_SERVER=OFF -DWHISPER_CURL=OFF -DWHISPER_SDL2=OFF \
  -DWHISPER_COREML=OFF -DGGML_METAL=ON -DGGML_METAL_EMBED_LIBRARY=ON \
  -DGGML_BLAS=OFF -DGGML_OPENMP=OFF -DGGML_BUILD_TESTS=OFF \
  -DGGML_BUILD_EXAMPLES=OFF -DFETCHCONTENT_FULLY_DISCONNECTED=ON
"$CMAKE" --build local/native/whisper.cpp-1.9.6/build --target whisper-cli --parallel 4
```

The local configuration points to the resulting `ffmpeg` and `whisper-cli` binaries and to `local/models/ggml-base.en.bin`. The built executables had SHA-256 `7dc8a1e481c7db50a7787862b0a3f443b5237567b82fb4c1fea2a2d6b575c166` (FFmpeg) and `3667c86ebf93233cfee98282a6a024ebd9fba5136e9fe6a78f55080ddf6d8aa5` (Whisper) on this host. Locally compiled binary hashes may differ on other hosts.

Security review and residual risk: FFmpeg 9.1 has open advisories including [CVE-2026-151019](https://nvd.nist.gov/vuln/detail/CVE-2026-151019) and [CVE-2026-151043](https://nvd.nist.gov/vuln/detail/CVE-2026-151043) in optional filters excluded from this build. Whisper 1.9.6 contains the fix for [CVE-2026-110810](https://github.com/advisories/GHSA-v488-xqq5-cf9f) but still has [CVE-2026-150756](https://github.com/advisories/GHSA-wvfj-wp4h-3vf2) and other local input/model issues tracked by [Debian](https://security-tracker.debian.org/tracker/source-package/whisper.cpp). The application uses fixed CLI arguments, a checksum-verified model, local recordings and a restricted FFmpeg build. The user approved these native builds and the documented residual risks on 2026-12-19. Bundled miniaudio 0.11.24 has [CVE-2026-32837](https://github.com/advisories/GHSA-grfx-q7pf-j7ff), and stb_vorbis 1.22 has [CVE-2023-45678](https://nvd.nist.gov/vuln/detail/cve-2023-45678). To reduce this parser exposure, the coach now constructs a fresh PCM-only WAV from the normalized audio and discards uploaded metadata before invoking Whisper. The original recording remains available for playback. Advisory checks against upstream and public vulnerability records are not a guarantee of vulnerability-free native code. Review patched releases before production release acceptance.

Verification used the release's bundled public JFK audio sample, an AAC/M4A fixture generated using the built-in macOS encoder, and an isolated local Coach server. FFmpeg reported only file input/output protocols. Whisper reported `use gpu = 1`, `MTL0 (Apple M5)`, and `using MTL0 backend`, completing the 11-second sample in approximately 1.27 seconds. The live API returned a matching transcript, preserved the original recording across restart, and reported database and speech service readiness. Physical microphone and browser recording acceptance remain listed below.

#### Acceptance testing

Use the [physical voice acceptance worksheet](docs/MILESTONE_4_ACCEPTANCE.md)
to execute and record these checks. On 2026-12-20, Graphify confirmed the code
graph was current. Physical microphone/browser checks remain pending; automated
fixtures do not establish physical-device acceptance.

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

- [x] Implement a startup dependency check with actionable messages for required application dependencies and configured services, including FFmpeg, the Whisper executable/model and the oMLX endpoint/model when applicable. Print the local application URL and preserve text/manual fallback when optional services are unavailable.
- [x] Verify startup with valid configuration, missing speech dependencies and an unavailable model server (automated checks with controlled service availability).

On 2026-12-20, all 51 regression tests passed on macOS, including startup
diagnostics and existing persistence, restore, deletion, cancellation and retry
fixtures. Startup tests simulate service availability; live oMLX acceptance
remains pending. The current local model provider is `mock`. Remaining checks
and execution instructions are in the [shared acceptance worksheet](docs/MILESTONE_4_ACCEPTANCE.md).
No third-party artifacts were installed. A fresh advisory scan remains pending:
`pip-audit` is absent from the application environment and PATH. The worksheet
includes the approved-tool prerequisite and audit commands.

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
- At this stage, macOS, microphone, transcription and the live oMLX deployment still required verification on the target host.

- The full suite passed all 32 tests on Windows. Milestone 2 adds fake-clock and API coverage for valid and ineligible delayed recall, progression at levels 4 and 5, ambiguous review, one-level demotion and floor, review intervals, corrections across restart, and migration from a milestone 1 database with an existing assessment.
- A second headless Edge smoke test exercised due-review selection, independent recall, promotion, the evidence dialog, and an audited correction that recomputed coverage. All observed requests stayed on loopback.
- Milestone 3 verification covers quick-answer intent, non-pilot branches, local save and resume, exact resume verification, both interview feedback checkpoints, persisted artifact retry, seven-day readiness, and a mastery final that reopens a skipped skill and subsequently passes after fresh evidence. All 39 automated tests passed on Windows.
- A headless Edge smoke test passed for quick explanation, resume file import, end-of-interview scoring, difficulty commands, a diagram submission, and the readiness report. Observed page traffic stayed on loopback.
- All 43 automated tests passed on Windows. The voice tests used generated WAV recordings and mocked transcription and covered corrupt and silent audio, upload limits, pause metrics, edits, idempotent submission, retry, cancellation, restart recovery, deletion, and text fallback.
- A headless Edge smoke test passed with mocked microphone capture and transcription. It played back the stored audio, checked unsupported MIME and microphone-denial messages, reused a reviewed transcript as an answer, and saved practice comfort ratings. Observed requests stayed on loopback. At this stage, physical microphone capture and live FFmpeg and whisper.cpp processing remained unverified.
- The milestone 5 Windows suite passed all 47 tests, including HTTP model errors, response repair and schema fallback, cancellation, retry after restart, JSON and audio export, rejected imports, confirmed restore, and deletion.
- A headless Edge smoke test used the separate model fixture and exercised keyboard submission, service status, JSON and ZIP download, attempt deletion, preview and restore, resume, and clearing local data. Browser requests stayed on loopback.
- On 2026-12-19, `pip-audit` reported no known vulnerabilities in the pinned Python requirements or copied Windows environment. Project inspection found no Vite, Vitest or associated malicious impersonation package. Repeat dependency audits on the target macOS environment after installation and before release.
- The public-repository review on 2026-12-19 added dependency hashes from official PyPI release metadata without changing package versions and installed the approved macOS dependencies with hash enforcement. `pip-audit` reported no known vulnerabilities in either the hashed requirements or the installed macOS packages. All 49 tests passed on macOS with Python 3.13.17. The upstream Starlette test adapter deprecation warning remains. The review also added local configuration validation, safeguards against storing private data in served static directories, browser resource isolation headers, and exclusion of the configured model credential from native speech subprocesses.

## Context management

Run `graphify update coach` from the repository root to refresh the source graph locally. Query a specific feature with `graphify query "How does answer submission reach SQLite?" --graph coach/graphify-out/graph.json --budget 500`. The first graph indexed the API, session controller, tutor adapter, database, and browser code. Scope extraction to `coach` to keep private data and local configuration out of the graph. Generated output is ignored.

The milestone 2 graph includes the evidence reducer and dashboard queries. For review changes, query `graphify query "How does submitting recall change mastery and future review dates?" --graph coach/graphify-out/graph.json --budget 500`.

The milestone 3 graph adds the course, question-bank, assessment-report, and browser journey modules. Query a particular journey to narrow the retrieval scope before editing it.
