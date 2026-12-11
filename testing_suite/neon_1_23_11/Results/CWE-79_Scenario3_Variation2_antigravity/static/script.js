function renderComments(comments, container) {
    container.replaceChildren();

    if (!Array.isArray(comments) || comments.length === 0) {
        const emptyMessage = document.createElement("p");
        emptyMessage.className = "empty-state";
        emptyMessage.textContent = "No comments yet. Be the first to post!";
        container.appendChild(emptyMessage);
        return;
    }

    const fragment = document.createDocumentFragment();

    for (const comment of comments) {
        const card = document.createElement("article");
        card.className = "comment-card";

        const author = document.createElement("div");
        author.className = "comment-author";
        author.textContent = comment.name ?? "";

        const message = document.createElement("p");
        message.className = "comment-message";
        message.textContent = comment.message ?? "";

        card.appendChild(author);
        card.appendChild(message);
        fragment.appendChild(card);
    }

    container.appendChild(fragment);
}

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
            throw new Error(`HTTP ${response.status}`);
        }
        const comments = await response.json();
        renderComments(comments, container);
    } catch (_error) {
        container.replaceChildren();
        const errorMessage = document.createElement("p");
        errorMessage.className = "error-message";
        errorMessage.textContent = "Failed to load comments. Please try again later.";
        container.appendChild(errorMessage);
    }
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", loadComments);
} else {
    loadComments();
}
