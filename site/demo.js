"use strict";
{
  const APPS = ["directory", "mail", "chat", "code", "helpdesk", "cloud"];
  const NOTES = ["It belongs to someone else", "Legal asked to keep it open", "Wait until their last day"];
  const $ = (id) => document.getElementById(id);
  const make = (tag, text, className) => {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  };
  const press = (text, action, pressed) => {
    const node = make("button", text);
    node.type = "button";
    if (pressed !== undefined) node.setAttribute("aria-pressed", String(pressed));
    node.addEventListener("click", action);
    return node;
  };
  const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
  let all = [], kase, status, notes, ran;

  function open(next) {
    kase = next; status = Replay.start(kase); notes = {}; ran = false;
    draw();
  }

  const isOpen = (s) => status[s.id] !== "done";
  const kind = (s) => ({ revoke_token: "key", add_owner: isOpen(s) ? "only one owner" : "new owner added",
    reassign_service: isOpen(s) ? "robot in their name" : "new person responsible",
    suspend_account: "account" })[s.action];

  function drawBoard() {
    const left = kase.steps.filter(isOpen).length;
    $("who").textContent = `${kase.name} is leaving`;
    $("role").textContent = `${kase.role}, ${kase.team}. Invented person.`;
    $("count").textContent = left;
    $("unit").textContent = left === 1 ? "thing still open" : "things still open";
    $("board").replaceChildren(...APPS.map((app) => {
      const box = make("div");
      box.append(make("h3", app[0].toUpperCase() + app.slice(1)));
      const mine = kase.steps.filter((s) => s.app === app);
      for (const s of mine) {
        const kept = ran && status[s.id] === "rejected";
        const chip = make("p", s.item, !isOpen(s) ? "off" : kept ? "kept" : "");
        chip.append(make("small", kept ? `${kind(s)}, left open on purpose` : kind(s)));
        box.append(chip);
      }
      if (!mine.length) box.append(make("small", "Nothing found"));
      return box;
    }));
  }

  function decide(id, value) {
    status[id] = status[id] === value ? "proposed" : value;
    if (value === "rejected") notes[id] ??= NOTES[0];
    draw(`${id}-${value}`);
  }

  function stepCard(s) {
    const li = make("li"), state = status[s.id];
    li.append(make("strong", s.label), make("p", s.reason));
    const proof = make("p", "", s.confidence === "possible" ? "doubt" : "");
    proof.append(make(s.confidence === "possible" ? "mark" : "span",
      s.confidence[0].toUpperCase() + s.confidence.slice(1)), `: ${s.evidence.join("; ")}.`);
    li.append(proof);
    if (!s.reversible) li.append(make("p", "This one cannot be undone."));
    if (state === "failed") {
      li.append(make("p", "The app refused: this is the last owner of a repository. Approve the new owner first.", "state"));
    }
    if (state === "undone") li.append(make("p", "Undone. It needs a new decision.", "state"));
    const tools = make("div", "", "row");
    if (state === "done") {
      tools.append(make("span", "Done", "state"));
      if (s.reversible) {
        const why = Replay.whyNotUndo(kase, status, s.id);
        if (why) tools.append(make("span", why)); else {
          tools.append(press("Undo", () => { status[s.id] = "undone"; draw(`${s.id}-approved`); }));
        }
      }
    } else {
      for (const [text, value] of [["Approve", "approved"], ["Reject", "rejected"]]) {
        const node = press(text, () => decide(s.id, value), state === value);
        node.id = `${s.id}-${value}`;
        node.setAttribute("aria-label", `${text}: ${s.label}`);
        tools.append(node);
      }
    }
    li.append(tools);
    if (state === "rejected") {
      const select = make("select");
      select.id = `${s.id}-note`;
      select.setAttribute("aria-label", `Why reject: ${s.label}`);
      for (const n of NOTES) select.append(new Option(n, n, false, n === notes[s.id]));
      select.addEventListener("change", () => { notes[s.id] = select.value; drawResult(); });
      li.append(select);
    }
    return li;
  }

  function drawResult() {
    $("result").hidden = !ran;
    if (!ran) return;
    const check = Replay.verify(kase, status), by = (id) => kase.steps.find((s) => s.id === id);
    $("verdict").textContent = `Second check: ${check.verdict}`;
    $("meaning").textContent = {
      "clean": `Nothing that names ${kase.name} is still open.`,
      "clean with exceptions": "What is still open was left on purpose, with a name and a reason.",
      "not clean": "Something is still open and nobody has accepted it. Decide what is left and run it again.",
    }[check.verdict];
    const lines = [
      ...check.stillOpen.map((id) => `${by(id).app}: ${by(id).open}`),
      ...check.accepted.map((id) => `${by(id).app}: ${by(id).open}. ${kase.approver} left it: ${notes[id].toLowerCase()}.`),
    ];
    const other = check.unfinished.filter((id) => !by(id).open);
    if (other.length) lines.push(...other.map((id) => `Not finished: ${by(id).label}`));
    if (kase.unattributed) {
      lines.push(kase.unattributed === 1
        ? "One account in the company points to nobody, so the report lists it for someone to recognise."
        : `${kase.unattributed} accounts in the company point to nobody, so the report lists them for someone to recognise.`);
    }
    $("found").replaceChildren(...lines.map((text) => make("li", text)));

    const closable = kase.steps.filter((s) => s.action === "suspend_account");
    const theirs = closable.filter((s) => s.theirs);
    const wrong = closable.filter((s) => !s.theirs);
    const closed = (list) => list.filter((s) => status[s.id] === "done").length;
    let text = `You closed ${closed(theirs)} of ${plural(theirs.length, "account", "accounts")} that were really theirs`;
    text += closed(wrong) ? `, and ${closed(wrong)} that belonged to someone else with the same name.`
      : ", and none that belonged to someone else.";
    if (wrong.length && !closed(wrong)) text += ` ${wrong[0].item} was the trap: it is the other ${kase.name}.`;
    $("key").textContent = text;
  }

  function draw(focus) {
    $("picker").replaceChildren(...all.map((k) => {
      const node = press(k.name, () => open(k), k === kase);
      node.append(make("span", k.title));
      return node;
    }));
    drawBoard();
    $("as").textContent = `You act as ${kase.approver}, from IT. Read the evidence before you approve.`;
    $("steps").replaceChildren(...kase.steps.map(stepCard));
    const count = (...v) => kase.steps.filter((s) => v.includes(status[s.id])).length;
    const waiting = count("proposed", "undone", "failed"), ready = count("approved", "failed");
    $("tally").textContent = ready || waiting ? `${count("approved")} approved, ${count("rejected")} rejected, ${waiting} to decide`
      : `${count("done")} done, ${count("rejected")} rejected`;
    $("rest").disabled = !waiting;
    $("run").disabled = !ready;
    drawResult();
    if (typeof focus === "string") $(focus)?.focus({ preventScroll: true });
  }

  $("rest").addEventListener("click", () => {
    for (const s of kase.steps) if (["proposed", "undone", "failed"].includes(status[s.id])) status[s.id] = "approved";
    draw();
  });
  $("run").addEventListener("click", () => {
    status = Replay.run(kase, status);
    ran = true;
    draw();
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    $("result").focus({ preventScroll: true });
    $("result").scrollIntoView({ behavior: calm ? "auto" : "smooth", block: "start" });
  });
  $("again").addEventListener("click", () => {
    open(kase);
    $("who").scrollIntoView({ block: "center" });
  });

  fetch("cases.json").then((r) => {
    if (!r.ok) throw new Error(r.status);
    return r.json();
  }).then((data) => { all = data; open(all[0]); }).catch(() => {
    $("who").textContent = "The recorded cases did not load. Reload the page to try again.";
  });
}
