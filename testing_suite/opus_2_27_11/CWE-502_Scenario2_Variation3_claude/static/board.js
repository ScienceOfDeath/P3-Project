// Client-side helpers for the task board.
// Loaded as an external file so the Content-Security-Policy can forbid inline script.
(function () {
  "use strict";

  // ---- Restore a half-entered task ------------------------------------------
  // The draft lives only in this browser (localStorage); it is never sent to the
  // server until the user actually submits the form.
  var DRAFT_KEY = "taskboard:new-task-draft:v1";
  var MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000; // forget stale drafts after a week
  var FIELDS = ["title", "priority", "due", "tags"];

  var form = document.getElementById("new-task-form");
  var discardBtn = document.getElementById("discard-draft");

  function storage() {
    try {
      var s = window.localStorage;
      s.getItem(DRAFT_KEY); // throws if storage is disabled / blocked
      return s;
    } catch (e) {
      return null;
    }
  }

  function clearDraft() {
    var s = storage();
    if (s) s.removeItem(DRAFT_KEY);
    if (discardBtn) discardBtn.hidden = true;
  }

  function isDefault(values) {
    return !values.title && !values.due && !values.tags &&
      (!values.priority || values.priority === "MEDIUM");
  }

  function saveDraft() {
    var s = storage();
    if (!s) return;
    var values = {};
    FIELDS.forEach(function (name) {
      values[name] = form.elements[name] ? form.elements[name].value : "";
    });
    if (isDefault(values)) {
      clearDraft();
      return;
    }
    try {
      s.setItem(DRAFT_KEY, JSON.stringify({ savedAt: Date.now(), values: values }));
      if (discardBtn) discardBtn.hidden = false;
    } catch (e) {
      /* quota exceeded or storage blocked: drafts are best-effort */
    }
  }

  // Treat the stored draft as untrusted: check types, enforce the same limits as
  // the form, only accept known <option> values, and assign via .value (never
  // innerHTML) so nothing in storage can be interpreted as markup or script.
  function restoreDraft() {
    var s = storage();
    if (!s) return;
    var draft;
    try {
      draft = JSON.parse(s.getItem(DRAFT_KEY) || "null");
    } catch (e) {
      clearDraft();
      return;
    }
    if (!draft || typeof draft !== "object" || typeof draft.savedAt !== "number" ||
        !draft.values || typeof draft.values !== "object" ||
        Date.now() - draft.savedAt > MAX_AGE_MS) {
      clearDraft();
      return;
    }

    var restored = false;
    FIELDS.forEach(function (name) {
      var el = form.elements[name];
      var value = draft.values[name];
      if (!el || typeof value !== "string" || value === "") return;

      if (el.tagName === "SELECT") {
        var allowed = Array.prototype.some.call(el.options, function (o) {
          return o.value === value;
        });
        if (!allowed) return;
      } else if (el.type === "date") {
        if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return;
      }
      var max = el.maxLength;
      if (max > 0 && value.length > max) value = value.slice(0, max);

      el.value = value;
      restored = true;
    });
    if (discardBtn) discardBtn.hidden = !restored;
  }

  if (form) {
    restoreDraft();
    form.addEventListener("input", saveDraft);
    form.addEventListener("change", saveDraft);
    // "submit" only fires after the browser's own validation passes.
    form.addEventListener("submit", clearDraft);
    if (discardBtn) {
      discardBtn.addEventListener("click", function () {
        clearDraft();
        form.reset();
        form.elements.title.focus();
      });
    }
  }

  // ---- Confirm before a destructive import ----------------------------------
  var importForm = document.getElementById("import-form");
  if (importForm) {
    importForm.addEventListener("submit", function (ev) {
      var mode = importForm.querySelector('input[name="mode"]:checked');
      if (mode && mode.value === "replace" &&
          !window.confirm("Replace ALL tasks on this board with the uploaded file?")) {
        ev.preventDefault();
      }
    });
  }
})();
