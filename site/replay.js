"use strict";
/* The rules of an exit, replayed in the browser on a case that the Python engine recorded.
   tests/test_demo.py runs this file against the engine with random decisions. */

const Replay = {
  /* status: {step id: proposed | approved | rejected | done | failed | undone} */
  start(kase) {
    return Object.fromEntries(kase.steps.map((s) => [s.id, "proposed"]));
  },

  // Runs what was approved, in plan order. Everything else is left alone.
  run(kase, status) {
    const next = { ...status };
    for (const step of kase.steps) {
      if (next[step.id] !== "approved" && next[step.id] !== "failed") continue;
      next[step.id] = step.needs.every((id) => next[id] === "done") ? "done" : "failed";
    }
    return next;
  },

  // Returns the reason why a step cannot be undone, or null.
  whyNotUndo(kase, status, id) {
    const step = kase.steps.find((s) => s.id === id);
    if (status[id] !== "done") return "It has not run.";
    if (!step.reversible) return "A revoked key cannot be restored. Issue a new one.";
    const closed = kase.steps.some((s) =>
      s.action === "suspend_account" && s.app === step.app && status[s.id] === "done");
    if (step.action === "add_owner" && closed) return "Undo the account in this app first.";
    return null;
  },

  // The second check: what still names the person, and whether someone accepted it.
  verify(kase, status) {
    const live = kase.steps.filter((s) => s.open && status[s.id] !== "done");
    const accepted = live.filter((s) => status[s.id] === "rejected").map((s) => s.id);
    const stillOpen = live.filter((s) => status[s.id] !== "rejected").map((s) => s.id);
    const unfinished = kase.steps
      .filter((s) => !["done", "rejected"].includes(status[s.id])).map((s) => s.id);
    let verdict = accepted.length ? "clean with exceptions" : "clean";
    if (stillOpen.length || unfinished.length) verdict = "not clean";
    return { verdict, stillOpen, accepted, unfinished };
  },
};

if (typeof module !== "undefined") module.exports = Replay;
