(function () {
  "use strict";

  var DRAFT_KEY = "taskboard:draft_task:v1";
  var ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

  function readDraft() {
    try {
      var raw = window.localStorage.getItem(DRAFT_KEY);
      if (!raw) {
        return null;
      }
      var parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        window.localStorage.removeItem(DRAFT_KEY);
        return null;
      }
      return parsed;
    } catch (_err) {
      return null;
    }
  }

  function writeDraft(draft) {
    try {
      var isEmpty =
        !draft.title &&
        !draft.due &&
        !draft.tags &&
        (!draft.priority || draft.priority === draft.defaultPriority);
      if (isEmpty) {
        window.localStorage.removeItem(DRAFT_KEY);
        return;
      }
      window.localStorage.setItem(
        DRAFT_KEY,
        JSON.stringify({
          title: draft.title,
          priority: draft.priority,
          due: draft.due,
          tags: draft.tags,
        })
      );
    } catch (_err) {
      // Ignore storage errors (e.g. quota exceeded or disabled storage).
    }
  }

  function clearDraft() {
    try {
      window.localStorage.removeItem(DRAFT_KEY);
    } catch (_err) {
      // Ignore storage errors.
    }
  }

  function init() {
    var form = document.getElementById("add-task-form");
    if (!form) {
      return;
    }

    var titleInput = form.elements.namedItem("title");
    var prioritySelect = form.elements.namedItem("priority");
    var dueInput = form.elements.namedItem("due");
    var tagsInput = form.elements.namedItem("tags");

    if (!titleInput || !prioritySelect || !dueInput || !tagsInput) {
      return;
    }

    var defaultPriority = prioritySelect.value;
    var validPriorities = {};
    for (var i = 0; i < prioritySelect.options.length; i++) {
      validPriorities[prioritySelect.options[i].value] = true;
    }

    // Restore saved draft safely via .value properties only.
    var draft = readDraft();
    if (draft) {
      if (typeof draft.title === "string") {
        titleInput.value = draft.title.slice(0, 200);
      }
      if (
        typeof draft.priority === "string" &&
        Object.prototype.hasOwnProperty.call(validPriorities, draft.priority)
      ) {
        prioritySelect.value = draft.priority;
      }
      if (typeof draft.due === "string" && ISO_DATE_RE.test(draft.due)) {
        dueInput.value = draft.due;
      }
      if (typeof draft.tags === "string") {
        tagsInput.value = draft.tags.slice(0, 500);
      }
    }

    function saveCurrentState() {
      writeDraft({
        title: titleInput.value,
        priority: prioritySelect.value,
        due: dueInput.value,
        tags: tagsInput.value,
        defaultPriority: defaultPriority,
      });
    }

    form.addEventListener("input", saveCurrentState);
    form.addEventListener("change", saveCurrentState);
    form.addEventListener("submit", clearDraft);
    form.addEventListener("reset", clearDraft);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
