// Purpose: candidate interview page logic (Phase 2). The server decides what is shown next; this file only
// displays it. The link token stays in the URL fragment and is sent in a header, never in a URL.
"use strict";

const MAX_CHARS = 4000;
const POLL_MS = 2000;
const token = location.hash.slice(1);
const byId = (id) => document.getElementById(id);
const answerBox = byId("answer");
let question = null;
let pollTimer = null;

class RequestError extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

async function call(method, path, body, keepalive = false) {
  let response;
  try {
    response = await fetch(path, {
      method,
      keepalive,
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new RequestError("offline", "The server could not be reached. Check your connection and try again.");
  }
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new RequestError(result.error || "server_error", result.message || "Something went wrong. Please try again.");
  }
  return result;
}

function show(id, message = "") {
  clearTimeout(pollTimer);
  const changed = byId(id).hidden;
  for (const section of document.querySelectorAll("section")) section.hidden = section.id !== id;
  byId("message").textContent = message;
  if (changed) byId(id).querySelector("h1").focus();
}

// Unsent text survives a refresh in this tab only, and is removed once the answer is sent.
const draftKey = () => `draft:${question.number}:${question.text}`;

function updateCounter() {
  const length = [...answerBox.value.trim()].length;
  const over = length > MAX_CHARS;
  byId("counter").textContent = `${length.toLocaleString("en")} of ${MAX_CHARS.toLocaleString("en")} characters` +
    (over ? ". Only the first 4,000 will be kept." : "");
  byId("counter").classList.toggle("over", over);
}

function showQuestion(next, message) {
  const isNew = !question || question.number !== next.number;
  question = next;
  if (isNew) {
    byId("progress").textContent =
      `Question ${next.number} · Topic ${next.topic_number} of ${next.topic_count}: ${next.topic}`;
    byId("question-text").textContent = next.text;
    answerBox.value = sessionStorage.getItem(draftKey()) || "";
  }
  updateCounter();
  show("question", message);
}

function render(state, message = "") {
  byId("role").textContent = state.role;
  byId("role").hidden = false;
  if (state.status === "not_started") {
    const deadline = new Date(state.expires_at).toLocaleString([], { dateStyle: "long", timeStyle: "short" });
    byId("deadline").textContent = `The link works until ${deadline} (your local time).`;
    byId("deadline").hidden = false;
    return show("welcome", message);
  }
  if (state.status === "completed") {
    // Starts the review. It goes on if the page is closed, and the server retries it later if it fails.
    if (state.finish_pending) call("POST", "/api/complete", undefined, true).catch(() => {});
    return show("done", message);
  }
  if (state.status !== "in_progress") return show(state.status); // expired or closed
  if (state.step === "question") return showQuestion(state.question, message);
  show("thinking", message);
  if (state.step === "ready") return run("POST", "/api/next");
  pollTimer = setTimeout(() => run("GET", "/api/state"), POLL_MS);
}

function fail(error) {
  if (error.code === "unknown_link") return show("invalid");
  show("retry", error.message);
}

async function run(method, path) {
  try {
    render(await call(method, path));
  } catch (error) {
    fail(error);
  }
}

async function sendAnswer(event) {
  event.preventDefault();
  const answer = answerBox.value.trim();
  if (!answer) {
    byId("message").textContent = "Please enter an answer.";
    return answerBox.focus();
  }
  const sent = draftKey();
  show("thinking");
  try {
    const state = await call("POST", "/api/answer", { number: question.number, answer });
    sessionStorage.removeItem(sent);
    let message = "";
    if (state.duplicate) message = "That question was already answered, so your first answer was kept.";
    if (state.truncated) message = "Your last answer was longer than 4,000 characters, so only the first 4,000 were kept.";
    render(state, message);
  } catch (error) {
    if (error.code === "try_again") {
      sessionStorage.removeItem(sent); // The answer itself was saved; only the next question is missing.
      return fail(error);
    }
    if (error.code === "unknown_link") return fail(error);
    show("question", error.message); // Not confirmed as saved: keep the text so it can be sent again.
  }
}

if (!token) {
  show("invalid");
} else {
  byId("start").addEventListener("click", () => {
    show("thinking");
    run("POST", "/api/start");
  });
  byId("finish-early").addEventListener("click", () => show("confirm"));
  byId("keep-going").addEventListener("click", () => show("question"));
  byId("finish-now").addEventListener("click", () => {
    sessionStorage.removeItem(draftKey());
    run("POST", "/api/finish");
  });
  byId("try-again").addEventListener("click", () => run("GET", "/api/state"));
  byId("answer-form").addEventListener("submit", sendAnswer);
  answerBox.addEventListener("input", () => {
    sessionStorage.setItem(draftKey(), answerBox.value);
    byId("message").textContent = "";
    updateCounter();
  });
  run("GET", "/api/state");
}
