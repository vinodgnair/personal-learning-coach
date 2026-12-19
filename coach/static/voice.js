"use strict";

function initializeVoice() {
  const dialog = el("voice-dialog");
  const exercise = el("voice-exercise");
  const history = el("voice-history");
  const playback = el("voice-playback");
  const transcript = el("voice-transcript");
  const before = el("voice-before");
  const after = el("voice-after");
  const consent = el("voice-consent");
  const pending = (recording) => ["recorded", "transcribing"].includes(recording?.status);
  let context, settings, recordings, current, recorder, captureTimer, pollTimer, unsaved;
  let working = false;

  function message(text = "") {
    el("voice-status").textContent = text;
  }

  function updateButtons() {
    el("voice-close").disabled = working || Boolean(recorder);
    el("voice-record").disabled = !settings || working || Boolean(recorder) || !consent.checked || Boolean(unsaved);
    el("voice-stop").hidden = !recorder;
    el("voice-stop").disabled = recorder?.state === "inactive";
    el("voice-upload-retry").hidden = !unsaved || working;
    history.disabled = working || Boolean(recorder);
    exercise.disabled = working || Boolean(recorder);
    before.disabled = exercise.disabled;
  }

  async function work(operation) {
    if (working) return;
    working = true;
    updateButtons();
    message();
    try {
      await operation();
    } catch (error) {
      message(error.message);
    } finally {
      working = false;
      updateButtons();
    }
  }

  function updateExercise() {
    el("voice-prompt").textContent = settings.exercises.find((item) => item.id === exercise.value)?.prompt ?? "";
  }

  async function open(mode) {
    const attempt = session?.attempt;
    const editing = mode === "answer" && session.question.status === "open" && !el("answer").readOnly;
    context = { mode, editing, attempt, sessionId: session?.id };
    settings = null;
    recordings = [];
    current = null;
    unsaved = null;
    consent.checked = false;
    before.value = "";
    el("voice-title").textContent = mode === "practice" ? "Voice practice" : "Session recordings";
    el("voice-capture").hidden = mode !== "practice" && !editing;
    el("voice-exercise-panel").hidden = mode !== "practice";
    el("voice-service").textContent = "";
    el("voice-review").hidden = true;
    el("voice-history-label").hidden = true;
    history.hidden = true;
    dialog.showModal();
    el("voice-title").focus();
    await work(async () => {
      settings = await api("/voice");
      consent.disabled = false;
      el("voice-service").textContent = {
        disabled: "Automatic transcription is off. You can enter a transcript manually.",
        unavailable: "Whisper or its model file is unavailable. Check local configuration or enter text.",
        mock: "Transcripts in this mode are simulated.",
      }[settings.stt] ?? "";
      exercise.replaceChildren(...settings.exercises.map((item) => new Option(item.title, item.id)));
      updateExercise();
      if (mode === "practice") recordings = settings.recordings;
      else if (mode === "session") recordings = await api("/sessions/" + context.sessionId + "/recordings");
      else recordings = attempt ? await api("/attempts/" + attempt.id + "/recordings") : [];
      updateHistory();
    });
  }

  function updateHistory(preferred) {
    history.replaceChildren(...recordings.map((recording) => new Option(
      new Date(recording.created_at).toLocaleString() +
      (recording.exercise ? " · " + settings.exercises.find((item) => item.id === recording.exercise).title : ""),
      recording.id,
    )));
    history.hidden = el("voice-history-label").hidden = recordings.length === 0;
    if (preferred) history.value = preferred;
    selectRecording();
  }

  function selectRecording() {
    current = recordings.find((item) => item.id === history.value);
    el("voice-review").hidden = !current;
    if (current) playback.src = "/api/recordings/" + current.id + "/audio";
    else playback.removeAttribute("src");
    playback.load();
    el("voice-original").open = false;
    el("voice-metrics").open = false;
    renderRecording();
  }

  function renderRecording() {
    clearTimeout(pollTimer);
    if (!current) return;
    const processing = pending(current);
    el("voice-job-status").textContent = current.error ?? ({
      recorded: "Waiting for local analysis…",
      transcribing: "Analyzing audio locally…",
      cancelled: "Analysis cancelled. The recording is saved.",
      transcript_ready: current.metrics?.quality_flags.includes("no_speech_detected")
        ? "No speech was detected. Try another recording or enter text." :
        current.metrics?.quality_flags.includes("empty_transcript")
          ? "The model returned no words. Listen and enter a transcript or record again."
          : current.transcript_source === "mock"
            ? "Simulated transcript. Replace it with what you said before using it as an answer."
            : "Listen and check the transcript before using it.",
    }[current.status] ?? "");
    el("voice-cancel").hidden = !processing;
    el("voice-retry").hidden = !["failed", "cancelled"].includes(current.status);
    el("voice-delete").hidden = processing;
    el("voice-original").hidden = !current.raw_transcript;
    el("voice-raw").textContent = current.raw_transcript ?? "";
    el("voice-editor").hidden = processing;
    el("voice-use").hidden = !context.editing;
    const raw = current.transcript_source === "mock" ? "" : current.raw_transcript;
    transcript.value = current.edited_transcript ?? raw ?? "";
    el("voice-comfort").hidden = context.mode !== "practice";
    after.value = current.comfort_after ?? "";
    showMetrics();
    if (processing) pollTimer = setTimeout(refreshJob, 400);
  }

  function showMetrics() {
    const metrics = current.metrics;
    const interview = session?.mode === "interview" || session?.mode === "final";
    const deferred = context.mode === "answer" && interview &&
      (context.editing || session.question.status !== "answered" || session.feedback_policy === "session");
    el("voice-metrics").hidden = !metrics || deferred;
    const rows = el("voice-measurements");
    rows.replaceChildren();
    if (!metrics || deferred) return;
    addRow(rows, "Duration / estimated speech", metrics.duration_s + " s / " + metrics.speech_s + " s");
    addRow(rows, "Leading / trailing silence", metrics.leading_silence_s + " s / " + metrics.trailing_silence_s + " s");
    addRow(rows, "Internal pauses ≥ " + metrics.pause_threshold_s + " s",
      metrics.pauses.map(([start, end]) => start + "–" + end + " s").join(", ") || "None detected");
    if (metrics.relative_rms_dbfs !== null) addRow(rows, "Relative RMS", metrics.relative_rms_dbfs + " dBFS");
    if (metrics.words !== null) {
      addRow(rows, "Words / overall rate", metrics.words + " / " + metrics.wpm + " words/min");
      addRow(rows, "Estimated fillers", Object.entries(metrics.fillers)
        .filter(([, count]) => count).map(([word, count]) => word + " × " + count).join(", ") || "None found");
    }
    if (current.comfort_before || current.comfort_after) {
      addRow(rows, "Comfort before / after", [current.comfort_before, current.comfort_after]
        .map((value) => value ? value + " / 5" : "—").join(" · "));
    }
  }

  function replaceRecording(recording) {
    recordings = recordings.map((item) => item.id === recording.id ? recording : item);
    if (history.value === recording.id && dialog.open) {
      current = recording;
      renderRecording();
    }
  }

  async function refreshJob() {
    pollTimer = null;
    const id = current?.id;
    if (!id || !dialog.open) return;
    try {
      const result = await api("/jobs/" + id);
      if (!working && current?.id === id && dialog.open && pending(current)) replaceRecording(result);
    } catch (error) {
      message(error.message);
    }
    if (!pollTimer && dialog.open && pending(current)) pollTimer = setTimeout(refreshJob, 800);
  }

  async function beginRecording() {
    const formats = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"];
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      throw new Error("Microphone recording is unavailable here. Use a supported browser or enter text.");
    }
    const mimeType = formats.find((format) => MediaRecorder.isTypeSupported(format));
    if (!mimeType) throw new Error("This browser has no supported recording format. You can still enter text.");
    if (context.mode === "practice" && !before.reportValidity()) return;
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (error) {
      throw new Error(error.name === "NotAllowedError"
        ? "Microphone permission was denied. Allow access in your browser settings or enter text."
        : "The microphone could not be opened. Check your input device or enter text.");
    }
    const params = new URLSearchParams({ exercise: exercise.value });
    if (before.value) params.set("comfort_before", before.value);
    const chunks = [];
    try {
      const active = new MediaRecorder(stream, { mimeType });
      let captureError = false;
      active.addEventListener("dataavailable", (event) => chunks.push(event.data));
      active.addEventListener("error", () => {
        captureError = true;
        message("Recording stopped unexpectedly. Try again or enter text.");
      });
      active.addEventListener("stop", () => {
        clearTimeout(captureTimer);
        stream.getTracks().forEach((track) => track.stop());
        recorder = null;
        updateButtons();
        if (captureError) return;
        const blob = new Blob(chunks, { type: active.mimeType || mimeType });
        if (!blob.size) {
          message("No audio was captured. Try again or enter text.");
          return;
        }
        unsaved = { blob, practicePath: "/voice?" + params };
        work(uploadRecording);
      }, { once: true });
      active.start();
      recorder = active;
      captureTimer = setTimeout(() => stopRecording(), settings.max_duration_seconds * 1000);
      message("Recording…");
    } catch {
      stream.getTracks().forEach((track) => track.stop());
      throw new Error("Recording could not start. Try again or enter text.");
    }
  }

  function stopRecording() {
    if (recorder?.state === "recording") recorder.stop();
    updateButtons();
  }

  async function uploadRecording() {
    message("Saving audio locally…");
    const form = new FormData();
    form.append("audio", unsaved.blob, "recording");
    let path = unsaved.practicePath;
    if (context.mode === "answer") {
      await saveDraftIfChanged();
      context.attempt = await draft();
      path = "/attempts/" + context.attempt.id + "/audio";
    }
    const recording = await api(path, "POST", form);
    unsaved = null;
    if (context.attempt) context.attempt.has_recordings = true;
    recordings.unshift(recording);
    updateHistory(recording.id);
    message();
  }

  async function saveTranscript(use) {
    if (!after.reportValidity()) return;
    const text = transcript.value;
    if (use && !text.trim()) throw new Error("Enter the words you want to use as your answer.");
    const record = await api("/recordings/" + current.id + "/transcript", "PATCH", {
      text, comfort_after: after.value ? Number(after.value) : null,
    });
    replaceRecording(record);
    if (use) {
      const attempt = await draft();
      session.attempt = await api("/attempts/" + attempt.id + "/transcript", "PATCH", {
        text, artifact: artifactDraft(), recording_id: record.id,
      });
      session.attempt.has_recordings = true;
      el("answer").value = text;
      dialog.close();
      el("answer").focus();
    } else {
      message("Transcript saved.");
    }
  }

  el("voice-practice").addEventListener("click", () => open("practice"));
  el("voice-answer").addEventListener("click", () => open("answer"));
  el("voice-session").addEventListener("click", () => open("session"));
  consent.addEventListener("change", updateButtons);
  exercise.addEventListener("change", updateExercise);
  history.addEventListener("change", selectRecording);
  el("voice-record").addEventListener("click", () => work(beginRecording));
  el("voice-stop").addEventListener("click", stopRecording);
  el("voice-upload-retry").addEventListener("click", () => work(uploadRecording));
  el("voice-close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("cancel", (event) => {
    if (working || recorder) event.preventDefault();
  });
  dialog.addEventListener("close", () => {
    clearTimeout(pollTimer);
    playback.pause();
    playback.removeAttribute("src");
    playback.load();
  });
  el("voice-use").addEventListener("click", () => work(() => saveTranscript(true)));
  el("voice-save").addEventListener("click", () => work(() => saveTranscript(false)));
  for (const action of ["cancel", "retry"]) {
    el("voice-" + action).addEventListener("click", () => work(async () => {
      replaceRecording(await api("/jobs/" + current.id + "/" + action, "POST"));
    }));
  }
  el("voice-delete").addEventListener("click", () => work(async () => {
    if (!window.confirm("Permanently delete this local recording and its transcript?")) return;
    await api("/recordings/" + current.id, "DELETE");
    recordings = recordings.filter((item) => item.id !== current.id);
    if (context.attempt) context.attempt.has_recordings = recordings.length > 0;
    updateHistory();
    message("Recording deleted.");
  }));
}
