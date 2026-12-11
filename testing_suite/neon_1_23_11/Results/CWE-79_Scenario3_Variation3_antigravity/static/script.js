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
            const empty = document.createElement("p");
            empty.className = "empty-state";
            empty.textContent = "No comments yet. Be the first to post!";
            container.appendChild(empty);
            return;
        }

        const fragment = document.createDocumentFragment();

        for (const comment of comments) {
            const article = document.createElement("article");
            article.className = "comment";

            const header = document.createElement("div");
            header.className = "comment-header";

            const author = document.createElement("strong");
            author.className = "comment-author";
            author.textContent = comment.name ?? "";
            header.appendChild(author);

            if (comment.created_at) {
                const timestamp = document.createElement("span");
                timestamp.className = "comment-time";
                timestamp.textContent = comment.created_at;
                header.appendChild(timestamp);
            }

            const body = document.createElement("p");
            body.className = "comment-message";
            body.textContent = comment.message ?? "";

            article.appendChild(header);
            article.appendChild(body);
            fragment.appendChild(article);
        }

        container.appendChild(fragment);
    } catch (err) {
        container.replaceChildren();
        const errorEl = document.createElement("p");
        errorEl.className = "error";
        errorEl.textContent = "Failed to load comments. Please try again later.";
        container.appendChild(errorEl);
    }
}

loadComments();
