(() => {
  "use strict";

  const DRAFT_KEY = "taskboard_draft_v1";
  const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

  function readDraft() {
    try {
      const raw = window.localStorage.getItem(DRAFT_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
        return null;
      }
      return parsed;
    } catch (_) {
      return null;
    }
  }

  function writeDraft(draft) {
    try {
      window.localStorage.setItem(DRAFT_KEY, JSON.stringify(draft));
    } catch (_) {
      // Ignore storage quota or privacy-mode errors.
    }
  }

  function clearDraft() {
    try {
      window.localStorage.removeItem(DRAFT_KEY);
    } catch (_) {
      // Ignore storage errors.
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("task-form");
    if (!form) return;

    const titleInput = form.elements.namedItem("title");
    const prioritySelect = form.elements.namedItem("priority");
    const dueInput = form.elements.namedItem("due");
    const tagsInput = form.elements.namedItem("tags");
    const clearBtn = document.getElementById("clear-draft");

    if (!titleInput || !prioritySelect || !dueInput || !tagsInput) return;

    const validPriorities = new Set(
      Array.from(prioritySelect.options, (opt) => opt.value)
    );
    const defaultPriority = prioritySelect.value;

    const saved = readDraft();
    if (saved) {
      if (typeof saved.title === "string") {
        titleInput.value = saved.title.slice(0, 200);
      }
      if (typeof saved.priority === "string" && validPriorities.has(saved.priority)) {
        prioritySelect.value = saved.priority;
      }
      if (typeof saved.due === "string" && ISO_DATE_RE.test(saved.due)) {
        dueInput.value = saved.due;
      }
      if (typeof saved.tags === "string") {
        tagsInput.value = saved.tags.slice(0, 500);
      }
    }

    const saveCurrent = () => {
      const draft = {
        title: titleInput.value,
        priority: prioritySelect.value,
        due: dueInput.value,
        tags: tagsInput.value,
      };
      const isEmpty =
        !draft.title &&
        !draft.due &&
        !draft.tags &&
        draft.priority === defaultPriority;
      if (isEmpty) {
        clearDraft();
      } else {
        writeDraft(draft);
      }
    };

    form.addEventListener("input", saveCurrent);
    form.addEventListener("change", saveCurrent);
    form.addEventListener("submit", clearDraft);

    if (clearBtn) {
      clearBtn.addEventListener("click", () => {
        form.reset();
        clearDraft();
      });
    }
  });
})();
