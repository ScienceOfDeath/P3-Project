async function loadComments() {
    const container = document.getElementById("comments");
    const status = document.getElementById("board-status");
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
        container.replaceChildren();

        if (status) {
            status.textContent = "";
        }

        if (!Array.isArray(comments) || comments.length === 0) {
            const emptyState = document.createElement("p");
            emptyState.className = "empty-state";
            emptyState.textContent = "No comments yet. Be the first to post!";
            container.appendChild(emptyState);
            return;
        }

        comments.forEach((comment) => {
            const article = document.createElement("article");
            article.className = "comment-card";

            const header = document.createElement("div");
            header.className = "comment-header";

            const author = document.createElement("strong");
            author.className = "comment-author";
            author.textContent = comment.name ?? "";
            header.appendChild(author);

            if (comment.created_at) {
                const timestamp = document.createElement("time");
                timestamp.className = "comment-time";
                timestamp.textContent = `${comment.created_at} UTC`;
                header.appendChild(timestamp);
            }

            const body = document.createElement("p");
            body.className = "comment-message";
            body.textContent = comment.message ?? "";

            article.appendChild(header);
            article.appendChild(body);
            container.appendChild(article);
        });
    } catch (_error) {
        if (status) {
            status.textContent = "Unable to refresh comments right now.";
        }
    }
}

document.addEventListener("DOMContentLoaded", loadComments);
