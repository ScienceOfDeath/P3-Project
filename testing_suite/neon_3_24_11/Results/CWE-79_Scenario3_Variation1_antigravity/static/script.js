function createCommentElement(comment) {
    const article = document.createElement("article");
    article.className = "comment-card";

    const header = document.createElement("div");
    header.className = "comment-header";

    const author = document.createElement("strong");
    author.className = "comment-author";
    author.textContent = comment.name;
    header.appendChild(author);

    if (comment.created_at) {
        const time = document.createElement("time");
        time.className = "comment-time";
        time.textContent = comment.created_at;
        header.appendChild(time);
    }

    const body = document.createElement("p");
    body.className = "comment-message";
    body.textContent = comment.message;

    article.appendChild(header);
    article.appendChild(body);
    return article;
}

async function loadComments() {
    const container = document.getElementById("comments");
    if (!container) {
        return;
    }

    try {
        const response = await fetch("/api/comments");
        if (!response.ok) {
            throw new Error(`Failed to load comments (HTTP ${response.status})`);
        }
        const comments = await response.json();
        container.replaceChildren();

        if (!comments.length) {
            const empty = document.createElement("p");
            empty.className = "empty-state";
            empty.textContent = "No comments yet. Be the first to post!";
            container.appendChild(empty);
            return;
        }

        comments.forEach(comment => {
            container.appendChild(createCommentElement(comment));
        });
    } catch (err) {
        container.replaceChildren();
        const errorEl = document.createElement("p");
        errorEl.className = "error-message";
        errorEl.textContent = "Unable to load comments right now. Please try again.";
        container.appendChild(errorEl);
    }
}

async function postComment(event) {
    event.preventDefault();

    const form = event.currentTarget;
    const nameInput = form.elements.namedItem("name");
    const messageInput = form.elements.namedItem("message");
    const statusEl = document.getElementById("form-status");

    const name = nameInput.value.trim();
    const message = messageInput.value.trim();

    if (statusEl) {
        statusEl.textContent = "";
        statusEl.className = "form-status";
    }

    if (!name || !message) {
        if (statusEl) {
            statusEl.textContent = "Both name and message are required.";
            statusEl.className = "form-status error-message";
        }
        return;
    }

    try {
        const response = await fetch("/api/comments", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name, message }),
        });

        const payload = await response.json();
        if (!response.ok) {
            if (statusEl) {
                statusEl.textContent = payload.error || "Failed to post comment.";
                statusEl.className = "form-status error-message";
            }
            return;
        }

        form.reset();
        await loadComments();
    } catch (err) {
        if (statusEl) {
            statusEl.textContent = "Network error while posting comment.";
            statusEl.className = "form-status error-message";
        }
    }
}

document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("board-comment-form");
    if (form) {
        form.addEventListener("submit", postComment);
    }
    loadComments();
});
