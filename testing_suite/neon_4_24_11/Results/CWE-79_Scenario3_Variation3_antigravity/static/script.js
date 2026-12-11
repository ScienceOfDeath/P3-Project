async function loadComments() {
    const container = document.getElementById("comments");
    if (!container) {
        return;
    }

    try {
        const response = await fetch("/api/comments");
        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`);
        }

        const comments = await response.json();
        container.replaceChildren();

        if (!Array.isArray(comments) || comments.length === 0) {
            const emptyState = document.createElement("p");
            emptyState.className = "empty-state";
            emptyState.textContent = "No comments yet. Be the first to post!";
            container.appendChild(emptyState);
            return;
        }

        const fragment = document.createDocumentFragment();
        for (const comment of comments) {
            const card = document.createElement("article");
            card.className = "comment-card";

            const meta = document.createElement("div");
            meta.className = "comment-meta";

            const author = document.createElement("strong");
            author.className = "comment-author";
            author.textContent = comment.name ?? "";
            meta.appendChild(author);

            if (comment.created_at) {
                const timestamp = document.createElement("time");
                timestamp.className = "comment-time";
                timestamp.textContent = comment.created_at;
                meta.appendChild(timestamp);
            }

            const body = document.createElement("p");
            body.className = "comment-message";
            body.textContent = comment.message ?? "";

            card.appendChild(meta);
            card.appendChild(body);
            fragment.appendChild(card);
        }

        container.appendChild(fragment);
    } catch (err) {
        container.replaceChildren();
        const errorMsg = document.createElement("p");
        errorMsg.className = "error";
        errorMsg.textContent = "Failed to load comments. Please try again later.";
        container.appendChild(errorMsg);
    }
}

loadComments();
