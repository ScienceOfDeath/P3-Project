const form = document.getElementById("new-task");
const statusMessage = document.getElementById("task-status");
const submitButton = form.querySelector("button");
const fields = ["title", "priority", "due", "tags"];
const storageKey = "taskboard:draft:v1:" + window.location.pathname;
let submitting = false;

function restoreDraft() {
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey));
    if (!saved) {
      form.reset();
      return;
    }
    for (const name of fields) {
      if (typeof saved[name] === "string") {
        form.elements[name].value = saved[name];
      }
    }
  } catch {
    // The form still works if browser storage is unavailable or invalid.
  }
}

function saveDraft() {
  const draft = Object.fromEntries(fields.map((name) => [name, form.elements[name].value]));
  const saved = JSON.stringify(draft);
  try {
    localStorage.setItem(storageKey, saved);
  } catch {
    // Keep the current form usable even if storage is blocked or full.
  }
  return saved;
}

restoreDraft();
window.addEventListener("pageshow", (event) => {
  if (event.persisted && !submitting) {
    restoreDraft();
  }
});
form.addEventListener("input", saveDraft);
form.addEventListener("change", (event) => {
  if (event.target.name === "priority" || event.target.name === "due") {
    saveDraft();
  }
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (submitting) {
    return;
  }
  submitting = true;
  submitButton.disabled = true;
  statusMessage.hidden = true;
  const submittedDraft = saveDraft();
  try {
    const response = await fetch(form.action, {
      method: "POST",
      headers: { Accept: "application/json" },
      body: new URLSearchParams(new FormData(form)),
      redirect: "error",
    });
    if (response.status !== 204) {
      const errors = {
        400: "Check the task fields. Use up to 20 tags of up to 40 characters each.",
        403: "Reload the board and try again.",
        409: "The board already has 1,000 tasks.",
      };
      statusMessage.textContent = errors[response.status] || "The task could not be added. Try again.";
      statusMessage.hidden = false;
      return;
    }
    try {
      // Another edit may have been saved while the current request was in flight.
      if (localStorage.getItem(storageKey) === submittedDraft) {
        localStorage.removeItem(storageKey);
      }
    } catch {
      // A storage error does not affect the task saved on the server.
    }
    window.location.reload();
  } catch {
    statusMessage.textContent = "Could not confirm that the task was added. Check the board before retrying.";
    statusMessage.hidden = false;
  } finally {
    submitting = false;
    submitButton.disabled = false;
  }
});
