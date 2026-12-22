# Local voice acceptance worksheet

This worksheet covers outstanding acceptance for milestones 4 and 5.

Run on the target Mac with the existing approved native tools and model. Record
the date, macOS version, browser/version, microphone, configured speech backend,
model, and evaluator. Use disposable practice data. A simulated evaluator can
verify submission plumbing; record that limitation when assessing the session.

## Physical recording and learning

1. Start the coach using the README instructions. Check `/api/health` reports
   speech ready. Open voice practice, explicitly consent, and record a known
   passage containing “um” and “you know”. Leave two seconds of silence at each
   end and a three-second pause in the middle. Note approximate speaking time.
2. Stop recording and play the original. Record its browser MIME type from the
   upload request in developer tools. Confirm real transcription succeeds with
   this format and compare the words with the spoken passage.
3. Expand measurements. Compare duration, speech, leading/trailing silence,
   internal pause, relative volume, overall word rate, and whole-phrase fillers
   with the sample. These are estimates; document discrepancies. Repeat with
   quieter speech to check relative volume without treating it as calibration.
4. Save a correction and optional before/after comfort ratings. Reopen the
   recording and confirm the original transcript and corrected text both remain.
5. Open a learning question, consent and record an answer. Correct it, explicitly
   use it as the answer, and confirm no assessment appears until Submit. Submit
   and confirm assessment uses corrected words. Finish the session with speech
   measurements collapsed throughout.
6. Repeat in interview mode for question and session feedback policies. Confirm
   speech measurements appear only at the configured checkpoint. Confirm voice
   practice alone creates no technical mastery evidence.

## Failure, recovery, privacy and deletion

1. Deny microphone access and verify actionable text fallback. Check unsupported
   recording support in a browser without a supported MIME type if available;
   record any case that cannot be exercised physically.
2. Record silence. Confirm a no-speech message and manual transcript fallback.
   Use the automated voice tests for corrupt files and upload/duration limits.
3. With disposable data, make transcription unavailable, record, and confirm the
   original remains playable. Restore configuration and retry. Cancel a pending
   analysis and retry; ensure an obsolete result never replaces the current one.
4. Restart during analysis and confirm recovery reports interruption and retains
   audio. Save edited text, restart, resume and submit; confirm one assessment
   and no duplicate evidence on retry.
5. Inspect browser traffic: recordings and playback must use localhost. Verify
   offline transcription after disconnecting external networking. Inspect the
   configured data directory, delete an individual recording, and confirm its
   audio disappears while an already saved session answer remains.

For each step record pass/fail/not run, observed result, and any defect. Link
evidence from `IMPLEMENTATION_STATUS.md`; check acceptance boxes only after the
corresponding physical checks succeed. Do not include private audio in Git.

## Milestone 5: commands and setup

Run commands from the repository root using the existing approved environment:

```sh
.venv-macos/bin/python -m pytest -q tests -p no:cacheprovider --tb=short
.venv-macos/bin/python -m pytest -q tests/test_release.py tests/test_voice.py
.venv-macos/bin/python -m coach
```

The suite uses temporary databases and simulated model responses. Local HTTP
fixture tests require permission to bind loopback. Startup prints the application
URL and service diagnostics. Open that URL and use **Local data and services →
Check services**. Stop the application with Control-C before changing config.

1. Obtain the actual base URL, served model ID and authentication requirements
   from your running oMLX installation. In ignored `coach.local.toml`, set
   `model.provider = "openai-compatible"`, `model.base_url` and `model.model_id`.
   If required, set `model.api_key_env` to an environment variable name and supply
   the token in your terminal environment. Never record the token in evidence.
   Restart and confirm `/api/health` reports `llm: ready`.
2. Submit a real answer. Record response time and observe Activity Monitor for
   peak memory. While evaluation runs, start transcription and confirm inference
   is serialized. Record the actual model configuration in README after success.
3. Complete diagnostic placement, learning with hints and a fresh question,
   recall, and a later unprompted recall at least 24 hours after teaching. Check
   that assistance and a single correct answer cannot promote mastery. Do not
   change the system clock to claim delayed recall acceptance.
4. Complete resume defence, architecture and customer discovery interviews,
   testing both feedback checkpoints. Verify resume claims explicitly first.
   Submit an artifact and check quoted evidence and limitations; the coach must
   not claim to have executed it. Exercise quick explanation, preparation course
   readiness, and mastery final coverage with a failed skill reopening.
5. Stop oMLX during a disposable session. Confirm startup reports unavailable,
   drafts remain editable and answers survive restart. Restore oMLX, retry, and
   confirm one assessment. Cancel an evaluation and verify no late result commits.
   For forced HTTP errors, malformed JSON, grounding repair, schema fallback and
   restart/idempotency checks, run `tests/test_release.py`; these use fixtures.
   Record any live timeout or schema/repair behavior actually observed separately.
6. With disposable data, save and resume a draft across restart. Export JSON and
   ZIP, inspect original audio in ZIP, preview and confirm JSON restore, and
   compare progress/review dates. Reject invalid JSON. Delete an attempt and
   check audio removal and recalculated progress, then clear all disposable data.
   JSON restore does not reattach audio files.
7. Use Tab, Shift-Tab, Enter, Space and Escape to navigate, submit and operate
   dialogs and recording controls. Check focus visibility and return of focus.
8. Disconnect internet while retaining the configured local model connection.
   Complete the physical voice learning flow above. Inspect browser Network
   requests and local server connections; record that traffic remains on loopback
   or the configured private endpoint. Browser traffic alone cannot verify backend
   network isolation.

## Dependency and release evidence

An approved `pip-audit` installation is required for these commands; if absent,
review and approve its exact artifacts/dependencies under AGENTS.md before
installing it. Do not install new tooling just to run this worksheet.

```sh
pip-audit --disable-pip --require-hashes -r requirements-dev.txt
pip-audit --path .venv-macos/lib/python3.13/site-packages
.venv-macos/bin/python -m pip freeze
```

If pip is unavailable in the environment, obtain installed versions with
`importlib.metadata` rather than installing pip. Verify installed versions against
the lock files and artifact provenance against the recorded approved hashes.
Recheck native/model hashes from the integration record, review current upstream
advisories, and obtain acceptance for outstanding findings before release.
Record scanner version/date, findings, accepted risks, actual native tools/model,
oMLX settings without secrets, regression result, and physical acceptance results.
Only then update the milestone completion statuses.
