# Personal Learning & Interview Coach

A local-first learning and interview preparation application with a Socratic tutor, mastery tracking, spaced recall, interview practice, and optional microphone recording and transcription. The initial curriculum covers AI solutions architecture and consulting. Additional curricula can be imported as versioned JSON.

The application uses Python, FastAPI, SQLite, and vanilla browser JavaScript. It serves the browser on localhost and supports a configurable local OpenAI-compatible language model and whisper.cpp transcription. It defaults to simulated model feedback and disabled automatic transcription, so the text workflows can be explored without model downloads.

Development is in progress. The text workflows are implemented. Live microphone, transcription and oMLX integration still need target-device acceptance testing. See [implementation status](IMPLEMENTATION_STATUS.md).

## Run the coach

Startup prints the configured local URL, dependency diagnostics and model
availability. Missing optional services preserve text entry and manual review.
See the [milestones 4 and 5 acceptance worksheet](docs/MILESTONE_4_ACCEPTANCE.md)
for regression commands and target-device release checks.

From the project directory, using Python 3.11 or newer. On macOS:

```sh
python3 -m venv .venv-macos
source .venv-macos/bin/activate
python -m pip install --require-hashes --only-binary=:all: --index-url https://pypi.org/simple -r requirements.txt
python -m coach
```

On Windows (PowerShell):

```powershell
py -3 -m venv .venv
& .venv/Scripts/python.exe -m pip install --require-hashes --only-binary=:all: --index-url https://pypi.org/simple -r requirements.txt
& .venv/Scripts/python.exe -m coach
```

Open http://127.0.0.1:8000. Start a diagnostic, answer or skip the three questions, then choose a skill to practise. For a deterministic demo of the practice path, submit a brief response such as “I'm unsure.” Use **Save and exit** to keep your draft and resume later. Provisional levels and feedback in this pilot are simulated.

The dashboard shows mastery, coverage, and due reviews. Choose **Start due review** when a review becomes available, or select a skill to inspect its evidence and record an assessment correction. The text coach supports all branches of the bundled curriculum. You can import another curriculum as JSON.

Use **Quick explanation or tutoring** for either a short answer or an ongoing diagnostic. **Practice interview** offers resume defence, an architecture scenario, and customer discovery, with feedback after each question or at the end. Paste or import a resume and explicitly confirm excerpts before the coach uses them as verified facts. During learning and final assessment, you can submit a text, code, or diagram artifact for review.

**Courses and readiness** offers seven-day preparation or a mastery course. The preparation course presents each day's activities and produces a readiness report. A mastery course requires the skill targets, one independent final question per skill, and an integrative problem. **Save state** returns a session ID you can use to resume within this installation.

The mock evaluator simulates scores and evidence. To walk through the level gates without waiting for the live adapter, start a sufficiently detailed demo answer with `[demo-strong]`. The review scheduler still applies the normal delay and scenario rules.

The application uses your operating system's local application data directory. On macOS this is `~/Library/Application Support/Personal Learning Coach`. To override it or change the port, copy [config.example.toml](config.example.toml) to the Git-ignored `coach.local.toml`, or use `COACH_CONFIG` to select a TOML file outside the source tree or under the ignored `local/` directory. The default `model.provider = "mock"` exercises the coach without a model server.

Use a private data directory outside the source tree. Local configuration, databases, recordings, resume files, exports, virtual environments and downloaded models may contain sensitive content. Keep them out of Git, including when using custom filenames. The supplied `.gitignore` covers the default files and common local paths.

Install the test dependencies with `python -m pip install --require-hashes --only-binary=:all: --index-url https://pypi.org/simple -r requirements-dev.txt`, then run `python -m pytest -q tests`. On Windows, substitute `& .venv/Scripts/python.exe` for `python`.

If the environment was created with an installed `uv`, you can use `uv pip sync --python .venv-macos/bin/python --require-hashes --only-binary :all: --default-index https://pypi.org/simple requirements-dev.txt` to install the same pinned test environment on macOS.

## Record and transcribe locally

Open **Voice practice** to try the microphone and practise speaking, or use **Record or review audio** on a session question. Grant microphone permission, select **Record**, then stop and replay. Review or correct the transcript before choosing **Use as answer**. Submit the answer separately when ready. You can type directly if the microphone or transcription is unavailable. Recording review includes optional estimated speech metrics and lets you delete individual recordings.

For macOS, install FFmpeg and CMake from your trusted package manager and build the local Whisper CLI from an approved upstream release. Select and verify the release, artifact hashes or signatures, and security advisories before building or running downloaded code. Keep the checkout and model files outside the tracked source tree, such as in the ignored `local/` directory. The example uses the English-only GGML base model. [whisper.cpp setup and supported models](https://github.com/ggml-org/whisper.cpp#quick-start)

For the verified Apple Silicon integration, see the [macOS native integration record](IMPLEMENTATION_STATUS.md#verified-macos-native-integration-2026-12-19), which documents the exact restricted FFmpeg build, Whisper CLI build, model hashes and outstanding native dependency advisories. The verified local installation uses the Git-ignored `local/` directory.

```sh
brew install ffmpeg cmake
```

After obtaining and verifying the selected whisper.cpp release, run from that checkout:

```sh
cmake -B build
cmake --build build --config Release
sh ./models/download-ggml-model.sh base.en
```

Verify the downloaded model against its trusted upstream digest before configuring it for inference.

In the project's `coach.local.toml`, configure paths to the local files. Keep FFmpeg on `PATH` or configure `speech.ffmpeg` explicitly.

```toml
[speech]
backend = "whisper.cpp"
whisper_cli = "/absolute/path/to/whisper.cpp/build/bin/whisper-cli"
model = "/absolute/path/to/whisper.cpp/models/ggml-base.en.bin"
```

Restart the coach and check that `/api/health` reports `stt` as `ready`. To check offline operation after installation, disconnect from the network and record a short phrase on localhost. Play it back, check the generated words, then correct and save the transcript. Originals are stored in the local data directory under `recordings`. Use `speech.backend = "mock"` for simulated transcripts or `"disabled"` for manual entry. The Windows automated tests use generated PCM WAV recordings and simulated transcripts.

## Run the OpenAI-compatible model fixture

Start the fixture in a separate terminal using the application environment. It serves the same `/v1/models` and `/v1/chat/completions` routes the Coach uses with oMLX, and returns simulated feedback without downloading a model. [OpenAI Chat Completions reference](https://developers.openai.com/api/reference/resources/chat)

```sh
python -m coach.mock_openai --port 8011
```

On Windows (PowerShell):
```powershell
& .venv/Scripts/python.exe -m coach.mock_openai --port 8011
```

Set these values in `coach.local.toml` and start the coach as usual.

```toml
[model]
provider = "openai-compatible"
base_url = "http://127.0.0.1:8011/v1"
model_id = "coach-fixture"
```

Use **Local data and services → Check services** to verify the configured model ID. For a live oMLX deployment, use its actual endpoint and served model ID. Enable `allow_lan` explicitly if the model is on another trusted private-network device. Prefer HTTPS for a remote model endpoint because learner text and any bearer token are transmitted to it. Set `api_key_env` to the name of an environment variable when authentication is required, and supply the token through that environment variable. When the model is unavailable, the answer remains saved for retry or manual notes.

## Back up, restore, and delete

Open **Local data and services** to download portable state JSON or a ZIP containing state JSON and original audio. To restore, select the JSON directly or extract `state.json` from the ZIP first. Preview and confirm the replacement. The JSON restore brings back curricula, sessions, attempts, notes, assessments, and review progress. The recording files in the ZIP are for separate playback and are not reattached by JSON restore.

Use **Manage attempts** to delete an individual attempt and its associated assessment and audio. The coach recalculates the affected progress. **Delete local data** clears local history and reinstalls the bundled curriculum.

## Development

See the [product requirements](PRD.md), [architecture](ARCHITECTURE.md), [implementation status](IMPLEMENTATION_STATUS.md), [tutor policy](TUTOR_POLICY.md), [curriculum](CURRICULUM.json) and [architecture decisions](ARCHITECTURE_DECISIONS.md). Contributors should follow the code navigation and dependency verification workflow in [AGENTS.md](AGENTS.md). The 24-hour recall threshold and one-level demotion are implementation defaults.

The application is designed for a single user on localhost. Its local HTTP interface is unauthenticated and should be kept on loopback. Public hosting and access by other users need a separate deployment design.

See [SECURITY.md](SECURITY.md) for vulnerability reporting and dependency maintenance.

## License

The project is available under the [MIT license](LICENSE). The tutor policy adapts the [Jane Street Socratic Tutor skill](https://github.com/janestreet/agent_skills/tree/master/socratic-tutor). See [third-party notices](THIRD_PARTY_NOTICES.md).
