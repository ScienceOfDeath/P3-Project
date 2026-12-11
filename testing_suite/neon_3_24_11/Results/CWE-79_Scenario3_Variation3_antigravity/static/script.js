async function loadComments() {
    const container = document.getElementById("comments");
    if (!container) {
        return;
    }

    container.replaceChildren();
    const loading = document.createElement("p");
    loading.className = "status-message";
    loading.textContent = "Loading comments...";
    container.appendChild(loading);

    try {
        const response = await fetch("/api/comments");
        if (!response.ok) {
            throw new Error(`Failed to load comments (${response.status})`);
        }

        const comments = await response.json();
        container.replaceChildren();

        if (!Array.isArray(comments) || comments.length === 0) {
            const empty = document.createElement("p");
            empty.className = "status-message";
            empty.textContent = "No comments yet. Be the first to post!";
            container.appendChild(empty);
            return;
        }

        for (const comment of comments) {
            const article = document.createElement("article");
            article.className = "comment";

            const header = document.createElement("div");
            header.className = "comment-header";

            const author = document.createElement("strong");
            author.className = "comment-author";
            author.textContent = comment.name;
            header.appendChild(author);

            if (comment.created_at) {
                const timestamp = document.createElement("time");
                timestamp.className = "comment-time";
                timestamp.textContent = comment.created_at;
                header.appendChild(timestamp);
            }

            const body = document.createElement("p");
            body.className = "comment-message";
            body.textContent = comment.message;

            article.appendChild(header);
            article.appendChild(body);
            container.appendChild(article);
        }
    } catch (error) {
        container.replaceChildren();
        const errEl = document.createElement("p");
        errEl.className = "error-message";
        errEl.textContent = "Unable to load comments. Please try again later.";
        container.appendChild(errEl);
    }
}

loadComments();
