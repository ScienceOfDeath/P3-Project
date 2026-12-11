function renderComments(comments, container) {
    container.replaceChildren();

    if (!comments.length) {
        const emptyMessage = document.createElement("p");
        emptyMessage.className = "empty-state";
        emptyMessage.textContent = "No comments yet. Be the first to post!";
        container.appendChild(emptyMessage);
        return;
    }

    const fragment = document.createDocumentFragment();

    for (const comment of comments) {
        const card = document.createElement("article");
        card.className = "comment";

        const author = document.createElement("h3");
        author.className = "comment-author";
        author.textContent = comment.name ?? "";

        const body = document.createElement("p");
        body.className = "comment-message";
        body.textContent = comment.message ?? "";

        card.appendChild(author);
        card.appendChild(body);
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
        const response = await fetch("/api/comments");
        if (!response.ok) {
            throw new Error(`Request failed with status ${response.status}`);
        }

        const comments = await response.json();
        if (!Array.isArray(comments)) {
            throw new Error("Unexpected response format");
        }

        renderComments(comments, container);
    } catch (_error) {
        container.replaceChildren();
        const errorMessage = document.createElement("p");
        errorMessage.className = "error-message";
        errorMessage.textContent = "Failed to load comments. Please try again later.";
        container.appendChild(errorMessage);
    }
}

loadComments();
