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
            empty.textContent = "No comments yet. Be the first to post one!";
            container.appendChild(empty);
            return;
        }

        comments.forEach(comment => {
            const article = document.createElement("article");
            article.className = "comment-card";

            const header = document.createElement("div");
            header.className = "comment-header";

            const author = document.createElement("p");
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
        });
    } catch (error) {
        container.replaceChildren();
        const errMsg = document.createElement("p");
        errMsg.className = "error-banner";
        errMsg.textContent = "Failed to load comments. Please refresh the page.";
        container.appendChild(errMsg);
    }
}

loadComments();
