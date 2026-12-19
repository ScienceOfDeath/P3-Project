async function loadComments() {
  const container = document.getElementById("comments");
  if (!container) {
    return;
  }

  try {
    const response = await fetch("/api/comments", {
      headers: { Accept: "application/json" },
    });

    if (!response.ok) {
      throw new Error(`Failed to load comments: ${response.status}`);
    }

    const comments = await response.json();

    if (!Array.isArray(comments)) {
      throw new Error("Unexpected comments response");
    }

    renderComments(comments, container);
  } catch (error) {
    console.error(error);
    // Keep the server-rendered comments if the API request fails.
  }
}

function renderComments(comments, container) {
  container.textContent = "";

  if (comments.length === 0) {
    const empty = document.createElement("p");
    empty.textContent = "No comments yet.";
    container.appendChild(empty);
    return;
  }

  const list = document.createElement("ul");

  for (const comment of comments) {
    const item = document.createElement("li");

    const name = document.createElement("strong");
    name.textContent = comment.name || "Anonymous";

    const time = document.createElement("small");
    time.textContent = comment.created_at || "";

    const message = document.createElement("p");
    message.textContent = comment.message || "";

    item.append(name, " ", time, message);
    list.appendChild(item);
  }

  container.appendChild(list);
}

async function postComment(form) {
  const nameInput = form.elements["name"];
  const messageInput = form.elements["message"];

  const payload = {
    name: nameInput.value.trim(),
    message: messageInput.value.trim(),
  };

  const response = await fetch("/post_comment", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.error || `Failed to post comment: ${response.status}`);
  }

  form.reset();
  await loadComments();
}

function initCommentForm() {
  const form = document.querySelector('form[data-comment-form="board"]');
  if (!form) {
    return;
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();

    postComment(form).catch((error) => {
      console.error(error);
      alert(error.message);

      // Fall back to the normal form submission if the AJAX request fails.
      form.submit();
    });
  });
}

document.addEventListener("DOMContentLoaded", () => {
  initCommentForm();
  loadComments();
});
