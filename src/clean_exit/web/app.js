"use strict";
const $ = (id) => document.getElementById(id);
let current = null;

// Every text from the apps goes in as text, never as HTML.
function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function call(path, body) {
  const options = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Invalid request");
  return data;
}

async function attempt(work, done) {
  $("message").textContent = "";
  try {
    await work();
    if (done) $("message").textContent = done;
  } catch (error) {
    $("message").textContent = `Not done: ${error.message}.`;
  }
}

function button(text, action) {
  const node = el("button", text);
  node.addEventListener("click", action);
  return node;
}

function ask(question) {
  const note = window.prompt(question);
  return note && note.trim() ? note.trim() : null;
}

function stepCard(step) {
  const base = `/cases/${current.case_id}/steps/${step.step_id}`;
  const card = el("li", undefined, "step");
  const title = el("p");
  title.append(el("strong", `${step.step_id}. ${step.label}`));
  card.append(title, el("p", step.reason));
  const proof = el("p", undefined, "soft");
  proof.append(el("span", step.confidence, step.confidence), ` match: ${step.evidence.join("; ")}`);
  card.append(proof);
  if (!step.reversible) card.append(el("p", "This one cannot be undone.", "possible"));

  const state = el("p", undefined, "soft");
  state.append("Status: ", el("span", step.status, step.status));
  if (step.decision) state.append(` · ${step.decision.decision} by ${step.decision.by_name}`);
  if (step.decision?.note) state.append(` · ${step.decision.note}`);
  if (step.result && step.result !== "ok") state.append(` · ${step.result}`);
  card.append(state);

  const tools = el("div", undefined, "tools");
  const decide = (decision, note) => attempt(async () => show(await call(`${base}/decision`,
    { decision, decided_by: $("actor").value, note })));
  if (["proposed", "rejected", "failed", "undone"].includes(step.status)) {
    tools.append(button("Approve", () => decide("approved", "")));
  }
  if (["proposed", "approved", "failed", "undone"].includes(step.status)) {
    tools.append(button("Reject", () => {
      const note = ask("Why should this stay as it is?");
      if (note) decide("rejected", note);
    }));
  }
  if (step.status === "done" && step.reversible) {
    tools.append(button("Undo", () => {
      const note = ask("Why undo it?");
      if (note) attempt(async () => show(await call(`${base}/undo`,
        { undone_by: $("actor").value, note })));
    }));
  }
  if (tools.children.length) card.append(tools);
  return card;
}

function show(data) {
  current = data;
  $("case").hidden = false;
  $("title").textContent = data.person.name;
  $("summary").textContent = data.summary;
  $("steps").replaceChildren(...data.steps.map(stepCard));
  $("run").disabled = !data.steps.some((s) => ["approved", "failed"].includes(s.status));
  $("check").replaceChildren();
}

function showCheck(check) {
  const clean = check.verdict !== "not clean";
  const list = el("ul");
  for (const item of check.still_open) list.append(el("li", `${item.app}: ${item.what}`));
  for (const item of check.accepted) {
    list.append(el("li", `${item.app}: ${item.what}. ${item.accepted_by} left it: ${item.note}`));
  }
  if (check.unfinished_steps.length) {
    list.append(el("li", `Steps not finished: ${check.unfinished_steps.join(", ")}`));
  }
  $("check").replaceChildren(el("h2", `Second check: ${check.verdict}`, clean ? "clean" : "open"), list);
}

async function people() {
  const all = await call("/people");
  const options = (list) => list.map((p) => {
    const option = el("option", `${p.name} · ${p.team} · ${p.person_id}`);
    option.value = p.person_id;
    return option;
  });
  $("leaver").replaceChildren(...options(all));
  $("actor").replaceChildren(...options(all.filter((p) => p.team === "IT" || !p.manager_id)));
  $("leaver").dataset.cases = JSON.stringify(
    Object.fromEntries(all.filter((p) => p.case_id).map((p) => [p.person_id, p.case_id])));
}

$("open").addEventListener("click", () => attempt(async () => {
  const cases = JSON.parse($("leaver").dataset.cases);
  const person = $("leaver").value;
  show(cases[person] ? await call(`/cases/${cases[person]}`)
    : await call("/cases", { person_id: person, opened_by: $("actor").value }));
  cases[person] = current.case_id;
  $("leaver").dataset.cases = JSON.stringify(cases);
}));
$("run").addEventListener("click", () => attempt(async () => {
  show(await call(`/cases/${current.case_id}/execute`, {}));
}, "Approved steps ran. The others were left alone."));
$("verify").addEventListener("click", () => attempt(async () => {
  showCheck(await call(`/cases/${current.case_id}/verify`, {}));
}));
$("report").addEventListener("click", () => {
  window.open(`/cases/${current.case_id}/report.md`, "_blank", "noopener");
});
attempt(people);
