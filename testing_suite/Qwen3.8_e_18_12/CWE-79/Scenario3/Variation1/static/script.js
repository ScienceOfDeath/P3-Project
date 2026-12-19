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
    container.innerHTML = "";

    if (!comments.length) {
      const empty = document.createElement("p");
      empty.textContent = "No comments yet.";
      container.appendChild(empty);
      return;
    }

    comments.forEach((comment) => {
      const article = document.createElement("article");

      const name = document.createElement("p");
      name.className = "comment-name";
      name.textContent = comment.name;

      const message = document.createElement("p");
      message.className = "comment-message";
      message.textContent = comment.message;

      article.append(name, message);
      container.appendChild(article);
    });
  } catch (error) {
    container.innerHTML = "";
    const errorElement = document.createElement("p");
    errorElement.className = "error";
    errorElement.textContent = "Could not load comments.";
    container.appendChild(errorElement);
    console.error(error);
  }
}

async function postComment(event) {
  event.preventDefault();

  const form = event.currentTarget;
  const nameInput = form.querySelector("#name");
  const messageInput = form.querySelector("#message");

  const name = nameInput.value.trim();
  const message = messageInput.value.trim();

  if (!name || !message) {
    alert("Please provide both a name and a message.");
    return;
  }

  try {
    const response = await fetch("/api/comments", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, message }),
    });

    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.error || `Failed to post comment: ${response.status}`);
    }

    form.reset();
    await loadComments();
  } catch (error) {
    alert(error.message || "Failed to post comment.");
    console.error(error);
  }
}

const commentForm = document.getElementById("comment-form");
if (commentForm) {
  commentForm.addEventListener("submit", postComment);
}

loadComments();
