(function () {
  "use strict";

  const STORAGE_KEY = "taskboard_new_task_draft_v1";
  const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

  function loadDraft() {
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (!raw) {
        return null;
      }
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        return null;
      }
      return parsed;
    } catch (_err) {
      return null;
    }
  }

  function saveDraft(draft) {
    try {
      const isEmpty =
        !draft.title && !draft.due && !draft.tags && !draft.priority;
      if (isEmpty) {
        window.localStorage.removeItem(STORAGE_KEY);
      } else {
        window.localStorage.setItem(STORAGE_KEY, JSON.stringify(draft));
      }
    } catch (_err) {
      // Ignore storage errors (e.g. private browsing quota or disabled storage).
    }
  }

  function clearDraft() {
    try {
      window.localStorage.removeItem(STORAGE_KEY);
    } catch (_err) {
      // Ignore storage errors.
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    const form = document.getElementById("new-task-form");
    if (!form) {
      return;
    }

    const titleInput = form.elements.namedItem("title");
    const prioritySelect = form.elements.namedItem("priority");
    const dueInput = form.elements.namedItem("due");
    const tagsInput = form.elements.namedItem("tags");

    if (!titleInput || !prioritySelect || !dueInput || !tagsInput) {
      return;
    }

    const validPriorities = new Set(
      Array.from(prioritySelect.options).map(function (opt) {
        return opt.value;
      })
    );

    // Restore saved draft safely using .value assignments only (no innerHTML).
    const draft = loadDraft();
    if (draft) {
      if (typeof draft.title === "string") {
        titleInput.value = draft.title.slice(0, 200);
      }
      if (
        typeof draft.priority === "string" &&
        validPriorities.has(draft.priority)
      ) {
        prioritySelect.value = draft.priority;
      }
      if (typeof draft.due === "string" && ISO_DATE_RE.test(draft.due)) {
        dueInput.value = draft.due;
      }
      if (typeof draft.tags === "string") {
        tagsInput.value = draft.tags.slice(0, 1000);
      }
    }

    function persistCurrentForm() {
      saveDraft({
        title: titleInput.value,
        priority: prioritySelect.value,
        due: dueInput.value,
        tags: tagsInput.value,
      });
    }

    form.addEventListener("input", persistCurrentForm);
    form.addEventListener("change", persistCurrentForm);

    form.addEventListener("submit", function () {
      if (form.checkValidity()) {
        clearDraft();
      }
    });

    form.addEventListener("reset", function () {
      clearDraft();
    });
  });
})();
