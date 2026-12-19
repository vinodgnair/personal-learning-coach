"use strict";

const el = (id) => document.getElementById(id);
let session = null;
let busy = false;
let selectedAssessment = null;
let lastSkillFocus = null;
let activeEvaluation = null;

async function api(path, method = "GET", body, signal) {
  const options = { method, signal };
  if (method !== "GET") {
    options.headers = { "X-Coach-Request": "1" };
    if (body instanceof FormData) {
      options.body = body;
    } else if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
  }
  const response = await fetch("/api" + path, options);
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    const message = typeof data.detail === "string" ? data.detail : "Check the form and try again.";
    throw new Error(message);
  }
  return response.json();
}

function showStatus(message = "", error = false) {
  if (el("skill-dialog").open) {
    el("skill-status").textContent = message;
    return;
  }
  const status = el("status");
  status.textContent = message;
  status.hidden = !message;
  status.toggleAttribute("data-error", error);
}

async function run(action) {
  if (busy) return;
  busy = true;
  showStatus();
  el("session").setAttribute("aria-busy", "true");
  try {
    await action();
  } catch (error) {
    showStatus(error.message, true);
  } finally {
    el("session").removeAttribute("aria-busy");
    busy = false;
  }
}

function remember(id) {
  const url = new URL(window.location.href);
  if (id) url.searchParams.set("session", id);
  else url.searchParams.delete("session");
  window.history.replaceState(null, "", url);
}

function render(data, focus = true) {
  session = data;
  remember(data.id);
  const active = data.status === "active";
  const learning = data.mode === "learning";
  const recall = data.mode === "recall";
  const assessment = ["interview", "final"].includes(data.mode);
  el("home").hidden = true;
  el("resume-state-form").hidden = true;
  el("session").hidden = false;
  el("progress").textContent = assessment ? modeNames[data.mode] + " · Question " + data.assessment_number +
    " of " + data.assessment_total : recall ? "Recall" : learning ? "Learning" :
    "Diagnostic · Question " + Math.min(data.diagnostic_count + 1, data.diagnostic_total) + " of " + data.diagnostic_total;
  el("session-title").textContent = data.status === "completed" ? "Session finished" :
    data.status === "paused" ? "Session paused" :
    data.placement ? "Provisional placement" : assessment ? modeNames[data.mode] :
    recall ? "Review question" : learning ? "Practice" : "Diagnostic";
  el("placement").hidden = !active || !data.placement;
  el("turn").hidden = !active || !data.question;
  el("timer").hidden = !active || learning || recall || assessment || Boolean(data.placement);
  el("pause").hidden = !active;
  el("resume").hidden = data.status !== "paused";
  el("complete").hidden = !active;
  el("home-button").hidden = active;
  el("commands").hidden = !active;
  el("command-progress").hidden = assessment;
  el("command-harder").hidden = !learning || !data.question;
  el("command-easier").hidden = !learning || !data.question;
  el("command-result").textContent = "";
  el("command-map").replaceChildren();
  renderReport(el("session-report"), data.report);
  el("voice-session").hidden = !data.has_recordings || data.status !== "completed";

  if (active && data.placement) renderPlacement(data.placement);
  if (active && data.question) renderTurn(data);
  updateTimer();
  if (focus) el(active && data.question ? "question" : "session-title").focus();
}

function renderPlacement(placement) {
  const list = el("placement-list");
  const select = el("skill");
  list.replaceChildren();
  select.replaceChildren();
  for (const skill of placement.skills) {
    const row = document.createElement("div");
    const name = document.createElement("dt");
    const rating = document.createElement("dd");
    name.textContent = skill.title;
    rating.textContent = skill.provisional_level === null ? "Unassessed" : skill.provisional_level + " / 5";
    row.append(name, rating);
    list.append(row);
    const option = new Option(skill.title, skill.id, false, skill.id === placement.recommended_skill_id);
    select.add(option);
  }
}

function renderTurn(data) {
  const { question, attempt, feedback } = data;
  const learning = data.mode === "learning";
  const recall = data.mode === "recall";
  const pending = attempt?.status === "submitted" || attempt?.status === "evaluating";
  const answered = question.status === "answered";
  const editing = !answered && !pending;
  const hasDraft = attempt?.status === "draft";

  const feedbackBox = el("feedback");
  feedbackBox.replaceChildren();
  feedbackBox.hidden = !feedback;
  if (feedback) {
    addFeedback("Answer excerpt", feedback.evidence[0]);
    addFeedback("Strength", feedback.strength);
    addFeedback("Next step", feedback.gap);
    showEvaluationDetails(feedbackBox, feedback);
  }
  el("guidance").hidden = !question.assistance_text;
  el("guidance").textContent = question.assistance_text ?? "";
  const progress = el("turn-progress");
  progress.replaceChildren();
  progress.hidden = !data.progress;
  if (data.progress) {
    const title = document.createElement("strong");
    title.textContent = "Confirmed mastery";
    const map = document.createElement("ul");
    for (const skill of data.progress.skills) {
      const item = document.createElement("li");
      item.textContent = skill.title + " · ";
      appendLevel(item, skill.mastery_level);
      if (skill.focused) item.append(" · Current focus");
      map.append(item);
    }
    progress.append(title, map);
  }
  el("question").textContent = question.text;
  el("answer-form").hidden = !editing && !pending;
  el("answer").value = hasDraft || pending ? attempt.edited_transcript : "";
  el("answer").readOnly = pending;
  el("voice-answer").hidden = !editing && !attempt?.has_recordings;
  fillArtifact(data, pending, editing);
  el("submitted-answer").hidden = !answered;
  el("submitted-answer").textContent = answered ? [
    attempt.edited_transcript, attempt.artifact ? "Submitted " + attempt.artifact.kind + "\n" + attempt.artifact.text : "",
  ].filter(Boolean).join("\n\n") : "";
  el("submit").textContent = pending ? "Retry evaluation" : "Submit answer";
  el("submit").disabled = attempt?.status === "evaluating";
  el("cancel-evaluation").hidden = attempt?.status !== "evaluating";
  el("manual-review").hidden = !pending && !answered;
  el("manual-note").value = attempt?.manual_note ?? "";
  el("save").hidden = !editing;
  const retry = learning && feedback?.outcome === "practice" && !question.assistance_level;
  const canAdvance = !learning || data.has_fresh_question;
  el("next").hidden = !answered || !canAdvance;
  const last = data.assessment_number === data.assessment_total;
  el("next").textContent = retry ? "Try again" : recall ? "Finish review" :
    data.mode === "interview" ? (last ? "Finish interview" : "Next question") :
    data.mode === "final" ? (last ? "Finish assessment" : "Next question") :
    !learning && data.diagnostic_count + 1 === data.diagnostic_total ? "Show placement" : "Next question";
  el("skip").hidden = answered || pending || !canAdvance;
  el("hint").hidden = !learning || !answered || !data.has_fresh_question;
  el("explain").hidden = !learning || pending || !data.has_fresh_question;
}

function addFeedback(label, text) {
  if (!text) return;
  const item = document.createElement("p");
  const name = document.createElement("strong");
  name.textContent = label + " ";
  item.append(name, document.createTextNode(text));
  el("feedback").append(item);
}

async function showHome() {
  const [saved] = await Promise.all([api("/sessions"), loadCourses()]);
  await loadCurricula();
  const dashboard = await api(dashboardPath());
  session = null;
  remember(null);
  el("session").hidden = true;
  el("home").hidden = false;
  el("resume-state-form").hidden = false;
  el("saved").hidden = saved.length === 0;
  const list = el("saved-list");
  list.replaceChildren();
  for (const entry of saved) {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "secondary";
    const date = new Date(entry.started_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
    button.textContent = modeNames[entry.mode] + " · " + date;
    button.addEventListener("click", () => run(async () => render(await api("/sessions/" + entry.id))));
    item.append(button);
    list.append(item);
  }
  renderDashboard(dashboard);
  if (!el("resume-text").dataset.loaded) {
    const resume = await api("/resume");
    el("resume-text").value = resume.text;
    el("resume-claims").value = resume.verified_claims.join("\n");
    el("resume-text").dataset.loaded = "true";
  }
}

function addRow(list, label, value) {
  const row = document.createElement("div");
  const name = document.createElement("dt");
  const detail = document.createElement("dd");
  name.textContent = label;
  detail.textContent = value;
  row.append(name, detail);
  list.append(row);
}

function appendLevel(element, level) {
  if (level === null) {
    element.append(document.createTextNode("Unassessed"));
    return;
  }
  const blocks = document.createElement("span");
  blocks.className = "level-blocks";
  blocks.setAttribute("aria-hidden", "true");
  blocks.textContent = "■".repeat(level) + "□".repeat(5 - level);
  element.append(blocks, document.createTextNode(" " + level + " / 5"));
}

function sessionButton(label, mode, skillId) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "secondary";
  button.textContent = label;
  button.addEventListener("click", () => run(async () => {
    render(await api("/sessions", "POST", { ...courseScope(), mode, skill_id: skillId }));
  }));
  return button;
}

function renderDashboard(data) {
  if (data.title !== "AI Solutions Architect / Consultant") {
    el("home-title").textContent = data.title;
  } else if (el("home-title").childElementCount === 0) {
    const em = document.createElement("em");
    em.textContent = "& Consultant";
    el("home-title").replaceChildren("AI Solutions Architect", document.createElement("br"), em);
  }
  updateBranches(data.branches);
  const summary = el("dashboard-summary");
  summary.replaceChildren();
  addRow(summary, "Confirmed mastery", data.mastery_percent === null ? "Unassessed" : data.mastery_percent + "%");
  addRow(summary, "Confirmed coverage", data.assessed + " of " + data.total + " skills");
  addRow(summary, "Due reviews", String(data.due_count));
  const recommendation = el("recommendation");
  recommendation.replaceChildren();
  if (data.recommendation?.kind === "review") {
    recommendation.append(sessionButton("Start due review", "recall", data.recommendation.skill_id));
  } else if (data.recommendation?.kind === "learn") {
    const label = "Recommended practice · " + data.recommendation.title;
    if (data.recommendation.diagnostic_complete) {
      recommendation.append(sessionButton(label, "learning", data.recommendation.skill_id));
    } else {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "secondary";
      button.textContent = label + " · Start diagnostic";
      button.addEventListener("click", () => run(async () => {
        render(await api("/sessions", "POST", { ...courseScope(), branch_id: data.recommendation.branch_id }));
      }));
      recommendation.append(button);
    }
  }

  const map = el("skill-map");
  const expanded = new Set([...map.querySelectorAll("details[open]")].map((item) => item.dataset.branch));
  const firstRender = map.childElementCount === 0;
  map.replaceChildren();
  for (const [index, branch] of data.branches.entries()) {
    const details = document.createElement("details");
    details.dataset.branch = branch.id;
    details.open = expanded.has(branch.id) || (firstRender && index === 0);
    const heading = document.createElement("summary");
    heading.textContent = branch.title;
    const list = document.createElement("ul");
    for (const skill of branch.skills) {
      const item = document.createElement("li");
      item.className = "skill-row";
      const name = document.createElement("button");
      name.type = "button";
      name.className = "quiet";
      name.dataset.skill = skill.id;
      name.textContent = skill.title;
      name.addEventListener("click", () => run(async () => {
        lastSkillFocus = skill.id;
        renderSkill(await api("/skills/" + skill.id));
        el("skill-dialog").showModal();
      }));
      const level = document.createElement("p");
      appendLevel(level, skill.mastery_level);
      level.append(" · Target " + skill.target_level);
      if (skill.provisional_level !== null) level.append(" · Provisional " + skill.provisional_level);
      const context = document.createElement("p");
      context.className = "mode";
      if (skill.due) context.textContent = "Review due";
      else if (skill.review_kind === "practice") context.textContent = "Practice after two other questions, or after leaving the current session";
      else if (skill.next_review_at) context.textContent = "Next review " + new Date(skill.next_review_at).toLocaleString();
      else if (skill.unmet_prerequisites.length) context.textContent = "Prerequisites: " + skill.unmet_prerequisites.join(", ");
      item.append(name, level);
      if (context.textContent) item.append(context);
      if (skill.due && skill.available) item.append(sessionButton("Review " + skill.title, "recall", skill.id));
      list.append(item);
    }
    details.append(heading, list);
    map.append(details);
  }
  el("dashboard").hidden = false;
}

function renderSkill(data) {
  el("skill-title").textContent = data.title;
  const summary = el("skill-summary");
  summary.textContent = "Confirmed mastery · ";
  appendLevel(summary, data.mastery_level);
  if (data.misconception) summary.append(" · Misconception: " + data.misconception);
  const list = el("evidence-list");
  list.replaceChildren();
  el("override-form").hidden = true;
  selectedAssessment = null;
  if (data.evidence.length === 0 && data.legacy_assessments.length === 0) {
    list.textContent = "There is no recorded mastery evidence for this skill.";
  }
  const outcomes = { demonstrated: "Demonstrated understanding", practice: "Needs practice", clarify: "Needs clarification" };
  for (const evidence of data.evidence) {
    const article = document.createElement("article");
    article.className = "evidence-item";
    const heading = document.createElement("h3");
    heading.textContent = outcomes[evidence.effective_outcome] + " · Level " + evidence.effective_level;
    const meta = document.createElement("p");
    const conditions = [
      evidence.mode, new Date(evidence.at).toLocaleString(), evidence.model,
      (evidence.independent_after_audit ?? evidence.independent) ? "Independent" : "Assisted or repeated",
    ];
    if (evidence.delayed) conditions.push("Delayed recall");
    if (!evidence.fresh) conditions.push("Previously seen scenario");
    if (evidence.transfer && evidence.fresh) conditions.push("Transfer observed");
    if (evidence.edge_case) conditions.push("Edge case observed");
    if (evidence.teach_back) conditions.push("Teach-back observed");
    meta.textContent = conditions.join(" · ");
    article.append(heading, meta);
    if (evidence.before !== evidence.after) {
      const change = document.createElement("p");
      change.textContent = "Confirmed mastery changed from " +
        (evidence.before ?? "unassessed") + " to " + evidence.after + ".";
      article.append(change);
    }
    for (const quote of evidence.quotes) {
      const block = document.createElement("blockquote");
      block.textContent = quote;
      article.append(block);
    }
    if (evidence.reviews.length > 0) {
      const original = document.createElement("p");
      original.textContent = "Original assessment · " + outcomes[evidence.outcome] + " · Level " + evidence.level;
      article.append(original);
      const revisions = document.createElement("ul");
      for (const revision of evidence.reviews) {
        const entry = document.createElement("li");
        entry.textContent = new Date(revision.created_at).toLocaleString() + " · " +
          outcomes[revision.outcome] + " · Level " + revision.level + " · " + revision.note;
        revisions.append(entry);
      }
      article.append(revisions);
    }
    const edit = document.createElement("button");
    edit.type = "button";
    edit.className = "secondary";
    edit.textContent = "Correct assessment";
    edit.addEventListener("click", () => {
      selectedAssessment = evidence.id;
      el("override-outcome").value = evidence.effective_outcome;
      el("override-level").value = evidence.effective_level;
      el("override-level").max = evidence.target;
      el("override-quote").value = "";
      el("override-note").value = "";
      el("override-form").hidden = false;
      el("override-note").focus();
    });
    article.append(edit);
    list.append(article);
  }
  for (const assessment of data.legacy_assessments) {
    const article = document.createElement("article");
    article.className = "evidence-item";
    const heading = document.createElement("h3");
    heading.textContent = "Text pilot assessment · Proposed level " + assessment.proposed_level;
    const meta = document.createElement("p");
    meta.textContent = new Date(assessment.submitted_at).toLocaleString() + " · " + assessment.model_id;
    article.append(heading, meta);
    for (const quote of assessment.quotes) {
      const block = document.createElement("blockquote");
      block.textContent = quote;
      article.append(block);
    }
    list.append(article);
  }
}

async function draft() {
  if (session.attempt && session.attempt.status !== "evaluated") return session.attempt;
  const attempt = await api("/attempts", "POST", {
    question_id: session.question.id,
    parent_attempt_id: session.attempt?.id ?? null,
  });
  session.attempt = attempt;
  return attempt;
}

async function saveDraft() {
  const attempt = await draft();
  session.attempt = await api("/attempts/" + attempt.id + "/transcript", "PATCH", {
    text: el("answer").value, artifact: artifactDraft(),
  });
}

async function saveDraftIfChanged() {
  if (el("answer-form").hidden || el("answer").readOnly) return;
  if (el("answer").value !== (session.attempt?.edited_transcript ?? "") ||
      JSON.stringify(artifactDraft()) !== JSON.stringify(session.attempt?.artifact ?? null)) await saveDraft();
}

async function submitAnswer() {
  if (!el("answer").value.trim() && !artifactDraft()) throw new Error("Enter an answer or submit an artifact.");
  const attempt = await draft();
  const key = attempt.idempotency_key ?? crypto.randomUUID();
  const path = "/attempts/" + attempt.id;
  const controller = new AbortController();
  activeEvaluation = { attemptId: attempt.id, controller };
  el("cancel-evaluation").hidden = false;
  el("submit").disabled = true;
  showStatus("Evaluating answer…");
  try {
    const result = await api(path + "/submit", "POST", {
      text: el("answer").value, artifact: artifactDraft(), idempotency_key: key,
    }, controller.signal);
    render(result.session);
    showStatus();
  } catch (error) {
    if (error.name === "AbortError") return;
    const result = await api(path).catch(() => null);
    if (result?.attempt.status === "submitted" || result?.attempt.status === "evaluated") {
      render(result.session, false);
    }
    throw error;
  } finally {
    activeEvaluation = null;
    el("cancel-evaluation").hidden = session?.attempt?.status !== "evaluating";
    el("submit").disabled = session?.attempt?.status === "evaluating";
  }
}

async function step(action, chosenSkill = null) {
  render(await api("/sessions/" + session.id + "/next", "POST", {
    action,
    question_id: session.question?.id ?? null,
    skill_id: chosenSkill,
  }));
}

function updateTimer() {
  if (!session || el("timer").hidden) return;
  const seconds = Math.max(0, Math.ceil((new Date(session.diagnostic_deadline) - Date.now()) / 1000));
  const minutesText = String(Math.floor(seconds / 60)).padStart(2, "0");
  el("timer").textContent = minutesText + ":" + String(seconds % 60).padStart(2, "0");
  const pending = ["submitted", "evaluating"].includes(session.attempt?.status);
  el("timebox").hidden = seconds > 0 || pending;
}

initializeJourneys();
initializeVoice();
initializeData();
el("cancel-evaluation").addEventListener("click", async () => {
  const running = activeEvaluation;
  const attemptId = running?.attemptId ?? session.attempt?.id;
  if (!attemptId) return;
  el("cancel-evaluation").disabled = true;
  try {
    const cancelled = await api("/attempts/" + attemptId + "/cancel", "POST");
    running?.controller.abort();
    render(cancelled.session, false);
    el("submit").focus();
    showStatus("Evaluation cancelled. Your answer is saved.");
  } catch (error) {
    showStatus(error.message, true);
  } finally {
    el("cancel-evaluation").disabled = false;
  }
});
el("save-note").addEventListener("click", () => run(async () => {
  const result = await api("/attempts/" + session.attempt.id + "/note", "PATCH", { text: el("manual-note").value });
  session.attempt.manual_note = result.manual_note;
  showStatus("Manual review note saved.");
}));
el("start").addEventListener("click", () => run(async () => render(await startDiagnostic())));
el("answer-form").addEventListener("submit", (event) => {
  event.preventDefault();
  run(submitAnswer);
});
el("choose-skill").addEventListener("submit", (event) => {
  event.preventDefault();
  run(() => step("next", el("skill").value));
});
for (const action of ["next", "hint", "skip", "explain"]) {
  el(action).addEventListener("click", () => run(() => step(action)));
}
el("save").addEventListener("click", () => run(async () => {
  await saveDraft();
  showStatus("Draft saved.");
}));
el("pause").addEventListener("click", () => run(async () => {
  await saveDraftIfChanged();
  await api("/sessions/" + session.id + "/pause", "POST");
  await showHome();
  el("home-title").focus();
}));
el("resume").addEventListener("click", () => run(async () => {
  render(await api("/sessions/" + session.id + "/resume", "POST"));
}));
el("complete").addEventListener("click", () => run(async () => {
  await saveDraftIfChanged();
  render(await api("/sessions/" + session.id + "/complete", "POST"));
}));
el("home-button").addEventListener("click", () => run(async () => {
  await showHome();
  el("home-title").focus();
}));
el("timebox").addEventListener("click", () => run(async () => {
  render(await api("/sessions/" + session.id));
}));
el("dashboard-refresh").addEventListener("click", () => run(async () => {
  renderDashboard(await api(dashboardPath()));
}));
el("cancel-override").addEventListener("click", () => {
  selectedAssessment = null;
  el("override-form").hidden = true;
  el("skill-title").focus();
});
el("skill-dialog").addEventListener("close", () => {
  const previous = [...el("skill-map").querySelectorAll("button[data-skill]")]
    .find((button) => button.dataset.skill === lastSkillFocus);
  (previous ?? el("dashboard-refresh")).focus();
});
el("override-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!selectedAssessment) return;
  run(async () => {
    const result = await api("/assessments/" + selectedAssessment + "/override", "POST", {
      outcome: el("override-outcome").value,
      level: Number(el("override-level").value),
      quote: el("override-quote").value.trim() || null,
      note: el("override-note").value,
    });
    renderSkill(result);
    el("skill-title").focus();
    showStatus("Correction saved.");
    renderDashboard(await api(dashboardPath()));
  });
});

window.setInterval(updateTimer, 1000);
run(async () => {
  const id = new URL(window.location.href).searchParams.get("session");
  if (id) {
    try {
      render(await api("/sessions/" + encodeURIComponent(id)), false);
    } catch (error) {
      await showHome();
      throw error;
    }
  } else {
    await showHome();
  }
});
