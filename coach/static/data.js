"use strict";

function initializeData() {
  const input = el("state-file");
  const confirmation = el("state-confirm");
  const dataStatus = el("data-result");
  const history = el("attempt-history");
  let preview = null;
  let offset = 0;

  api("/settings").then(({ model }) => {
    el("model-badge").textContent = model.provider === "mock" ? "Mock feedback" : "Local model · " + model.id;
  }).catch(() => {});

  function resetPreview() {
    preview = null;
    confirmation.checked = false;
    el("state-restore").disabled = true;
    el("state-preview").hidden = true;
  }

  function countLabel(number, singular, plural = singular + "s") {
    return number + " " + (number === 1 ? singular : plural);
  }

  async function uploadState(path, file, digest) {
    const headers = { "X-Coach-Request": "1", "Content-Type": "application/json" };
    if (digest) headers["X-Coach-State-Confirmation"] = digest;
    const response = await fetch("/api/state/import" + path, { method: "POST", headers, body: file });
    const result = await response.json();
    if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "Check the state file and retry.");
    return result;
  }

  async function resetHome() {
    activeCourse = null;
    selectedCurriculum = null;
    localStorage.removeItem("coach-curriculum");
    localStorage.removeItem("coach-course");
    delete el("resume-text").dataset.loaded;
    el("resume-confirm").checked = false;
    el("quick-answer").textContent = "";
    el("quick-answer").hidden = true;
    el("intent-choice").hidden = true;
    el("intent-text").value = "";
    el("resume-state").value = "";
    el("resume-file").value = "";
    el("curriculum-file").value = "";
    input.value = "";
    resetPreview();
    await showHome();
    offset = 0;
    if (history.open) await loadAttempts();
  }

  async function loadAttempts() {
    const result = await api("/data/attempts?" + new URLSearchParams({ offset }));
    if (!result.attempts.length && offset) {
      offset -= 20;
      return loadAttempts();
    }
    const list = el("attempt-list");
    list.replaceChildren();
    if (!result.attempts.length) reportText(list, "No saved attempts.");
    for (const attempt of result.attempts) {
      const row = document.createElement("div");
      row.className = "evidence-item";
      reportText(row, attempt.question);
      reportText(row, new Date(attempt.created_at).toLocaleString() + " · " + attempt.status);
      const button = document.createElement("button");
      button.type = "button";
      button.className = "quiet";
      button.textContent = "Delete attempt";
      button.addEventListener("click", () => run(async () => {
        if (!window.confirm("Permanently delete this attempt, its evaluation, and any attached recordings?")) return;
        await api("/attempts/" + attempt.id, "DELETE");
        await showHome();
        await loadAttempts();
        dataStatus.textContent = "Attempt deleted. Progress recalculated.";
        history.querySelector("summary").focus();
      }));
      row.append(button);
      list.append(row);
    }
    el("attempt-prev").hidden = offset === 0;
    el("attempt-next").hidden = !result.more;
  }

  history.addEventListener("toggle", () => { if (history.open) run(loadAttempts); });
  el("attempt-prev").addEventListener("click", () => run(async () => {
    offset -= 20;
    await loadAttempts();
  }));
  el("attempt-next").addEventListener("click", () => run(async () => {
    offset += 20;
    await loadAttempts();
  }));
  el("service-check").addEventListener("click", () => run(async () => {
    const { database, llm, stt } = await api("/health");
    el("service-result").textContent = ["Database " + database, "Model " + llm, "Transcription " + stt].join(" · ");
  }));
  input.addEventListener("change", resetPreview);
  confirmation.addEventListener("change", () => {
    el("state-restore").disabled = !preview || !confirmation.checked;
  });
  el("state-import").addEventListener("submit", (event) => {
    event.preventDefault();
    run(async () => {
      resetPreview();
      const file = input.files[0];
      if (!file) return;
      const summary = await uploadState("/preview", file);
      if (file !== input.files[0]) return;
      preview = { file, digest: summary.checksum };
      el("state-summary").textContent = [
        summary.curricula.map((item) => item.title + " " + item.version).join(", "),
        countLabel(summary.sessions, "session"), countLabel(summary.attempts, "attempt"),
        countLabel(summary.assessments, "assessment"), countLabel(summary.recordings, "recording") + " in source",
      ].filter(Boolean).join(" · ");
      el("state-preview").hidden = false;
      confirmation.focus();
    });
  });
  el("state-restore").addEventListener("click", () => run(async () => {
    if (!preview || !confirmation.checked) return;
    await uploadState("", preview.file, preview.digest);
    await resetHome();
    dataStatus.textContent = "State restored.";
    input.focus();
  }));
  el("erase-data").addEventListener("submit", (event) => {
    event.preventDefault();
    run(async () => {
      if (el("erase-confirm").value !== "DELETE") return;
      await api("/data?confirmation=DELETE", "DELETE");
      el("erase-confirm").value = "";
      await resetHome();
      dataStatus.textContent = "Local data deleted. The bundled curriculum is ready.";
      el("erase-panel").open = false;
      el("erase-panel").querySelector("summary").focus();
    });
  });
}
