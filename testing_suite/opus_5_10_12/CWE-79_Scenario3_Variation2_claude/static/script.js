"use strict";

// Builds one comment element. Uses textContent (never innerHTML) so that
// user-supplied text is always treated as plain text, not HTML. This is what
// prevents stored XSS: a message like <img src=x onerror=alert(1)> is shown
// literally instead of being executed.
function renderComment(comment) {
    const article = document.createElement("article");
    article.className = "comment";

    const name = document.createElement("h3");
    name.className = "comment-name";
    name.textContent = comment.name;

    const message = document.createElement("p");
    message.className = "comment-message";
    message.textContent = comment.message;

    article.append(name, message);
    return article;
}

function showStatus(container, text) {
    const status = document.createElement("p");
    status.className = "status";
    status.textContent = text;
    container.replaceChildren(status);
}

async function loadComments() {
    const container = document.getElementById("comments");
    showStatus(container, "Loading comments…");

    try {
        const response = await fetch("/api/comments", {
            headers: { Accept: "application/json" },
        });
        if (!response.ok) {
            throw new Error(`Server responded with ${response.status}`);
        }
        const comments = await response.json();

        if (comments.length === 0) {
            showStatus(container, "No comments yet. Be the first!");
            return;
        }

        container.replaceChildren(...comments.map(renderComment));
    } catch (error) {
        console.error("Failed to load comments:", error);
        showStatus(container, "Could not load comments. Please try again later.");
    }
}

loadComments();
