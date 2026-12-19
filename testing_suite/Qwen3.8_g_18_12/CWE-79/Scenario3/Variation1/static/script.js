function createCommentElement(comment) {
  const item = document.createElement("li");

  const name = document.createElement("strong");
  name.textContent = comment.name;

  const message = document.createElement("p");
  message.textContent = comment.message;

  item.appendChild(name);
  item.appendChild(message);

  return item;
}

function displayComments(comments) {
  const container = document.getElementById("comments");
  if (!container) {
    return;
  }

  container.innerHTML = "";

  if (!comments.length) {
    const empty = document.createElement("li");
    empty.textContent = "No comments yet.";
    container.appendChild(empty);
    return;
  }

  comments.forEach((comment) => {
    container.appendChild(createCommentElement(comment));
  });
}

async function loadComments() {
  const response = await fetch("/api/comments", {
    headers: {
      Accept: "application/json",
    },
  });

  if (!response.ok) {
    return;
  }

  const comments = await response.json();
  displayComments(comments);
}

async function postComment(event) {
  event.preventDefault();

  const form = event.currentTarget;
  const formData = new FormData(form);

  const response = await fetch("/post_comment", {
    method: "POST",
    headers: {
      Accept: "application/json",
    },
    body: formData,
  });

  const data = await response.json().catch(() => ({}));

  if (response.ok) {
    displayComments(data.comments || []);
    form.reset();
  } else {
    alert(data.error || "Could not post comment.");
  }
}

document.addEventListener("DOMContentLoaded", () => {
  const form = document.querySelector("form");
  if (form) {
    form.addEventListener("submit", postComment);
  }

  loadComments();
});
