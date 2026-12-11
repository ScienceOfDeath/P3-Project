"use strict";

// Builds a comment element using textContent only, so user-supplied
// text is never interpreted as HTML (prevents stored XSS).
function renderComment(comment) {
    const article = document.createElement("article");
    article.className = "comment";

    const header = document.createElement("header");
    const author = document.createElement("strong");
    author.textContent = comment.name;
    header.appendChild(author);

    const date = new Date(comment.created_at);
    if (!Number.isNaN(date.getTime())) {
        const time = document.createElement("time");
        time.dateTime = comment.created_at;
        time.textContent = date.toLocaleString();
        header.append(" · ", time);
    }

    const body = document.createElement("p");
    body.className = "message";
    body.textContent = comment.message;

    article.append(header, body);
    return article;
}

function showStatus(container, text) {
    const p = document.createElement("p");
    p.className = "status";
    p.textContent = text;
    container.replaceChildren(p);
}

async function loadComments() {
    const container = document.getElementById("comments");
    if (!container) return;

    try {
        const response = await fetch(container.dataset.apiUrl, {
            headers: { Accept: "application/json" },
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const comments = await response.json();

        if (comments.length === 0) {
            showStatus(container, "No comments yet. Be the first!");
            return;
        }
        container.replaceChildren(...comments.map(renderComment));
    } catch (err) {
        console.error("Failed to load comments:", err);
        showStatus(container, "Could not load comments. Please try again later.");
    }
}

loadComments();
