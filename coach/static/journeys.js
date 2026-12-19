"use strict";

let courses = [];
let activeCourse = null;
let selectedCurriculum = null;
const interviewNames = { resume: "Resume defence", architecture: "Architecture scenario", discovery: "Customer discovery" };
const rubricNames = { accuracy: "Conceptual accuracy", systems: "Systems thinking", application: "Application",
  tradeoffs: "Trade-offs", communication: "Communication structure" };
const modeNames = { diagnostic: "Diagnostic", learning: "Learning", recall: "Recall",
  interview: "Interview", final: "Final assessment" };

function courseScope() {
  if (!activeCourse) return selectedCurriculum ? {
    curriculum_id: selectedCurriculum.id, curriculum_version: selectedCurriculum.version,
  } : {};
  return {
    curriculum_id: activeCourse.curriculum_id,
    curriculum_version: activeCourse.version,
    course_id: activeCourse.id,
  };
}

function dashboardPath() {
  const scope = courseScope();
  return scope.curriculum_id ? "/dashboard?" + new URLSearchParams({
    curriculum_id: scope.curriculum_id, version: scope.curriculum_version,
  }) : "/dashboard";
}

function curriculumKey(item) { return item.id + "/" + item.version; }

async function loadCurricula() {
  const curricula = await api("/curricula");
  const selection = localStorage.getItem("coach-curriculum");
  selectedCurriculum = curricula.find((item) => curriculumKey(item) === selection) ?? curricula[0] ?? null;
  const current = courseScope();
  const select = el("curriculum-select");
  select.replaceChildren(...curricula.map((item) =>
    new Option(item.title + " · " + item.version, curriculumKey(item), false,
      item.id === current.curriculum_id && item.version === current.curriculum_version)));
}

function updateBranches(branches) {
  const control = el("branch");
  const previous = control.value;
  control.replaceChildren(...branches.map((branch) =>
    new Option(branch.title, branch.id, false, branch.id === previous)));
}

function skillList(items, element, textFor) {
  element.replaceChildren(...items.map((item) => {
    const row = document.createElement("li");
    row.textContent = textFor(item);
    return row;
  }));
}

function reportText(container, text, tag = "p") {
  const item = document.createElement(tag);
  item.textContent = text;
  container.append(item);
  return item;
}

function renderCourse() {
  const panel = el("course-panel");
  panel.hidden = courses.length === 0;
  const select = el("course-select");
  select.replaceChildren(new Option("No course selected", ""));
  for (const course of courses) {
    const label = (course.mode === "mastery" ? "Mastery course" : "Interview preparation") +
      " · " + course.title + (course.status === "completed" ? " · Completed" : "");
    select.add(new Option(label, course.id, false, activeCourse?.id === course.id));
  }
  const course = activeCourse;
  const learning = course?.status !== "completed" && !course?.expired;
  el("course-standalone").hidden = !course;
  el("course-final").hidden = !course || !learning || course.mode !== "mastery";
  el("course-final").disabled = Boolean(course?.blockers.length && !course?.final_session);
  el("course-final").textContent = course?.final_session ? "Resume final assessment" : "Start final assessment";
  el("course-finish").hidden = !course || course.status === "completed" || course.mode !== "timeboxed";
  el("course-finish").textContent = course?.expired ? "Save readiness report" : "Finish preparation";
  el("course-day").textContent = !course ? "" : course.mode === "timeboxed" ?
    "Day " + course.day + " of " + course.days + " · " + (course.plan.focus ?? "Preparation") :
    "Mastery course · " + course.status;
  el("course-plan").replaceChildren();
  if (course?.mode === "timeboxed" && learning) {
    for (const [name, duration] of Object.entries(course.plan.minutes)) {
      addRow(el("course-plan"), name.replaceAll("_", " "), duration + " min");
    }
  }
  el("course-blockers").textContent = course?.blockers.length ?
    course.blockers.length + " skills need attention before the final assessment." : "";
  skillList(course?.blockers ?? [], el("course-blocker-list"), (item) =>
    item.title + " · " + (item.reason === "fresh check" ? "Fresh independent check required" : "Target level required"));
  renderReport(el("course-report"), course?.report);
}

async function loadCourses() {
  courses = await api("/courses");
  const selection = localStorage.getItem("coach-course");
  activeCourse = courses.find((item) => item.id === selection) ?? null;
  renderCourse();
}

async function selectCourse(id) {
  if (id) localStorage.setItem("coach-course", id);
  else localStorage.removeItem("coach-course");
  await loadCourses();
  await loadCurricula();
  renderDashboard(await api(dashboardPath()));
}

function showScores(container, result) {
  if (result.content_score !== null && result.content_score !== undefined) {
    reportText(container, "Technical content " + result.content_score + " / 100");
  }
  if (result.communication_score !== null && result.communication_score !== undefined) {
    reportText(container, "Communication structure " + result.communication_score + " / 4");
  }
  if (result.interview_score !== null && result.interview_score !== undefined) {
    reportText(container, "Weighted interview score " + result.interview_score + " / 100");
  }
  for (const [key, value] of Object.entries(result.rubric ?? {})) {
    if (value !== null) reportText(container, rubricNames[key] + " " + value + " / 4");
  }
}

function showEvaluationDetails(container, feedback) {
  showScores(container, feedback);
  for (const claim of feedback.unverified_claims ?? []) reportText(container, "Confirm this claim: " + claim);
  if (feedback.artifact) {
    if (feedback.artifact.observation) reportText(container, feedback.artifact.observation);
    reportText(container, feedback.artifact.limitations);
  }
}

function renderReport(container, report) {
  container.replaceChildren();
  container.hidden = !report;
  if (!report) return;
  if (report.kind === "interview") {
    reportText(container, "Interview feedback", "h2");
    showScores(container, report);
    reportText(container, report.questions.length + " questions answered");
    for (const item of report.questions) {
      const section = document.createElement("details");
      reportText(section, item.question, "summary");
      for (const quote of item.evidence) reportText(section, quote, "blockquote");
      if (item.strength) reportText(section, item.strength);
      if (item.gap) reportText(section, item.gap);
      showEvaluationDetails(section, item);
      container.append(section);
    }
  } else if (report.kind === "mastery") {
    reportText(container, report.passed ? "Mastery course complete" : "Final assessment incomplete", "h2");
    reportText(container, report.covered_skills + " of " + report.required_skills + " skills covered");
    reportText(container, report.integrative_passed ? "Integrative problem passed" : "Integrative problem pending");
    const list = document.createElement("ul");
    skillList(report.items, list, (item) => item.title + " · " +
      (item.passed ? "Passed" : item.answered ? "Needs practice" : "Unanswered"));
    container.append(list);
    for (const item of report.items.filter((result) => result.evidence?.length)) {
      const section = document.createElement("details");
      reportText(section, item.title + " evidence", "summary");
      for (const quote of item.evidence) reportText(section, quote, "blockquote");
      if (item.next_step) reportText(section, item.next_step);
      container.append(section);
    }
  } else {
    reportText(container, "Readiness report", "h2");
    reportText(container, "Confirmed coverage " + report.assessed + " of " + report.total + " skills");
    if (report.mastery_percent !== null) reportText(container, "Confirmed mastery " + report.mastery_percent + "%");
    if (report.delayed_recall.length) {
      reportText(container, "Delayed recall", "h3");
      const delayed = document.createElement("ul");
      skillList(report.delayed_recall, delayed, (item) => item.title + " · " + new Date(item.last).toLocaleDateString());
      container.append(delayed);
    }
    if (report.gaps.length) {
      reportText(container, "Gaps and review dates", "h3");
      const gaps = document.createElement("ul");
      gaps.className = "report-list";
      skillList(report.gaps, gaps, (item) => item.title + " · " +
        (item.mastery_level === null ? "Unassessed" : item.mastery_level + " / 5") + " · Target " +
        item.target_level + (item.next_review_at ? " · Review " + new Date(item.next_review_at).toLocaleDateString() : "")
        + (item.misconception ? " · " + item.misconception : ""));
      container.append(gaps);
    }
    for (const item of report.interviews) {
      const section = document.createElement("section");
      reportText(section, interviewNames[item.track], "h3");
      showScores(section, item);
      container.append(section);
    }
  }
}

function artifactDraft() {
  if (el("artifact-panel").hidden || !el("artifact-text").value.trim()) return null;
  return { kind: el("artifact-kind").value, text: el("artifact-text").value };
}

function fillArtifact(data, pending, editing) {
  const artifact = data.attempt?.artifact;
  const visible = (data.mode === "learning" || data.mode === "final") && (editing || pending);
  el("artifact-panel").hidden = !visible;
  el("artifact-panel").open = Boolean(artifact);
  el("artifact-kind").value = artifact?.kind ?? "text";
  el("artifact-kind").disabled = pending;
  el("artifact-text").value = artifact?.text ?? "";
  el("artifact-text").readOnly = pending;
}

function startDiagnostic() {
  return api("/sessions", "POST", { ...courseScope(), branch_id: el("branch").value });
}

async function sendIntent(intent, item = el("intent-text").value) {
  if (!item.trim()) throw new Error("Enter a question or a tutoring request.");
  const scope = courseScope();
  const result = await api("/tutor/intent", "POST", {
    text: item, intent, ...scope, version: scope.curriculum_version,
  });
  el("intent-choice").hidden = result.intent !== "clarify";
  el("quick-answer").hidden = result.intent !== "quick";
  if (result.intent === "quick") el("quick-answer").textContent = result.answer;
  if (result.intent === "tutor") render(result.session);
}

async function learnerCommand(command) {
  const question_id = session.question?.id ?? null;
  if (["save state", "harder", "easier"].includes(command)) await saveDraftIfChanged();
  const response = await api("/sessions/" + session.id + "/command", "POST", { command, question_id });
  if (response.session) render(response.session);
  if (response.progress) {
    el("command-result").textContent = response.progress.assessed + " of " +
      response.progress.total + " skills confirmed · " + response.progress.due_count + " reviews due";
    const map = el("command-map");
    map.replaceChildren();
    for (const branch of response.progress.branches) {
      const details = document.createElement("details");
      reportText(details, branch.title, "summary");
      const list = document.createElement("ul");
      for (const skill of branch.skills) {
        const item = document.createElement("li");
        item.textContent = skill.title + " · ";
        appendLevel(item, skill.mastery_level);
        list.append(item);
      }
      details.append(list);
      map.append(details);
    }
  }
  if (response.state_id) showStatus("Saved session ID " + response.state_id);
}

function initializeJourneys() {
  el("curriculum-select").addEventListener("change", () => run(async () => {
    localStorage.setItem("coach-curriculum", el("curriculum-select").value);
    await selectCourse(null);
  }));
  el("curriculum-import").addEventListener("submit", (event) => {
    event.preventDefault();
    run(async () => {
      const file = el("curriculum-file").files[0];
      if (!file || file.size > 1000000) throw new Error("Choose a curriculum JSON file smaller than 1 MB.");
      const result = await api("/curricula", "POST", JSON.parse(await file.text()));
      localStorage.setItem("coach-curriculum", curriculumKey(result));
      await selectCourse(null);
      showStatus("Curriculum imported.");
    });
  });
  el("intent-form").addEventListener("submit", (event) => { event.preventDefault(); run(() => sendIntent("auto")); });
  el("intent-quick").addEventListener("click", () => run(() => sendIntent("quick")));
  el("intent-tutor").addEventListener("click", () => run(() => sendIntent("tutor")));
  el("course-form").addEventListener("submit", (event) => {
    event.preventDefault();
    run(async () => {
      const scope = courseScope();
      const result = await api("/courses", "POST", {
        mode: el("course-mode").value, curriculum_id: scope.curriculum_id, version: scope.curriculum_version,
      });
      await selectCourse(result.id);
      showStatus("Course started. Choose a branch for the diagnostic.");
    });
  });
  el("course-select").addEventListener("change", () => run(() => selectCourse(el("course-select").value)));
  el("course-standalone").addEventListener("click", () => run(() => selectCourse(null)));
  el("course-final").addEventListener("click", () => run(async () => {
    let result = await api("/courses/" + activeCourse.id + "/final", "POST");
    if (result.status === "paused") result = await api("/sessions/" + result.id + "/resume", "POST");
    render(result);
  }));
  el("course-finish").addEventListener("click", () => run(async () => {
    await api("/courses/" + activeCourse.id + "/complete", "POST");
    await selectCourse(activeCourse.id);
    showStatus("Readiness report saved.");
  }));
  el("interview-form").addEventListener("submit", (event) => {
    event.preventDefault();
    run(async () => render(await api("/sessions", "POST", {
      ...courseScope(), mode: "interview", track: el("interview-track").value,
      feedback_policy: el("interview-checkpoint").value,
    })));
  });
  el("resume-profile").addEventListener("submit", (event) => {
    event.preventDefault();
    run(async () => {
      const verified_claims = el("resume-claims").value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
      if (verified_claims.length && !el("resume-confirm").checked) throw new Error("Confirm the resume excerpts before saving.");
      await api("/resume", "PUT", { text: el("resume-text").value, verified_claims });
      showStatus("Resume saved locally.");
    });
  });
  el("resume-file").addEventListener("change", () => run(async () => {
    const file = el("resume-file").files[0];
    if (!file) return;
    if (!/\.(txt|md|markdown)$/i.test(file.name) || file.size > 120000) {
      throw new Error("Choose a text or Markdown resume smaller than 30,000 characters.");
    }
    const text = await file.text();
    if (text.length > 30000) throw new Error("The resume exceeds 30,000 characters.");
    el("resume-text").value = text;
    el("resume-claims").value = "";
    el("resume-confirm").checked = false;
    el("resume-text").focus();
  }));
  el("resume-state-form").addEventListener("submit", (event) => {
    event.preventDefault();
    run(async () => {
      const id = encodeURIComponent(el("resume-state").value.trim());
      const result = await api("/sessions/" + id + "/command", "POST", { command: "resume from" });
      render(result.session);
    });
  });
  for (const [id, command] of Object.entries({
    "command-progress": "show progress", "command-harder": "harder", "command-easier": "easier", "command-save": "save state",
  })) {
    el(id).addEventListener("click", () => run(() => learnerCommand(command)));
  }
}
