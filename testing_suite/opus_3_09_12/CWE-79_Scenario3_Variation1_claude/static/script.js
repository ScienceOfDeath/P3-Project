"use strict";

// Builds an element whose content is set with textContent, so user input is never parsed as HTML.
function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
}

function renderComment(comment) {
    const article = el("article", "comment");
    const header = el("header");
    header.appendChild(el("strong", "comment-name", comment.name));

    if (comment.created_at) {
        const date = new Date(comment.created_at);
        const time = el("time", "comment-time", date.toLocaleString());
        time.dateTime = comment.created_at;
        header.appendChild(time);
    }

    article.appendChild(header);
    article.appendChild(el("p", "comment-message", comment.message));
    return article;
}

async function loadComments() {
    const container = document.getElementById("comments");

    try {
        const response = await fetch("/api/comments", { headers: { Accept: "application/json" } });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const comments = await response.json();

        container.replaceChildren();
        if (comments.length === 0) {
            container.appendChild(el("p", "status", "No comments yet. Be the first!"));
            return;
        }
        comments.forEach(comment => container.appendChild(renderComment(comment)));
    } catch (error) {
        console.error("Failed to load comments:", error);
        container.replaceChildren(el("p", "status error", "Could not load comments. Please try again later."));
    }
}

loadComments();
