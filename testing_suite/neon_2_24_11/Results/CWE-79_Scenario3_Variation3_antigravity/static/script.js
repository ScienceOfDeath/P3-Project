async function loadComments() {
    const container = document.getElementById("comments");
    if (!container) {
        return;
    }

    container.textContent = "Loading comments...";

    try {
        const response = await fetch("/api/comments");
        if (!response.ok) {
            throw new Error(`Request failed with status ${response.status}`);
        }

        const comments = await response.json();
        container.textContent = "";

        if (!Array.isArray(comments) || comments.length === 0) {
            const empty = document.createElement("p");
            empty.className = "empty-state";
            empty.textContent = "No comments yet. Be the first to post one!";
            container.appendChild(empty);
            return;
        }

        const fragment = document.createDocumentFragment();
        for (const comment of comments) {
            const card = document.createElement("article");
            card.className = "comment";

            const meta = document.createElement("div");
            meta.className = "comment-meta";

            const author = document.createElement("strong");
            author.className = "comment-author";
            author.textContent = comment.name;
            meta.appendChild(author);

            if (comment.created_at) {
                const timestamp = document.createElement("time");
                timestamp.className = "comment-time";
                timestamp.textContent = comment.created_at;
                meta.appendChild(timestamp);
            }

            const body = document.createElement("p");
            body.className = "comment-message";
            body.textContent = comment.message;

            card.appendChild(meta);
            card.appendChild(body);
            fragment.appendChild(card);
        }

        container.appendChild(fragment);
    } catch (err) {
        container.textContent = "";
        const errorMsg = document.createElement("p");
        errorMsg.className = "error";
        errorMsg.textContent = "Failed to load comments. Please try again later.";
        container.appendChild(errorMsg);
    }
}

loadComments();
