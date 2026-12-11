function renderComment(comment) {
    const article = document.createElement("article");
    article.className = "comment-card";

    const header = document.createElement("header");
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
            throw new Error(`Failed to load comments (${response.status})`);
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
        comments.forEach((comment) => {
            fragment.appendChild(renderComment(comment));
        });
        container.appendChild(fragment);
    } catch (error) {
        container.replaceChildren();
        const errEl = document.createElement("p");
        errEl.className = "error-message";
        errEl.textContent = "Unable to load comments right now. Please try again later.";
        container.appendChild(errEl);
    }
}

async function postComment(event) {
    event.preventDefault();

    const form = event.currentTarget;
    const statusEl = document.getElementById("form-status");
    const submitBtn = form.querySelector("button[type='submit']");
    const nameInput = form.querySelector("[name='name']");
    const messageInput = form.querySelector("[name='message']");

    const name = nameInput ? nameInput.value.trim() : "";
    const message = messageInput ? messageInput.value.trim() : "";

    if (statusEl) {
        statusEl.textContent = "";
        statusEl.className = "form-status";
    }

    if (!name || !message) {
        if (statusEl) {
            statusEl.textContent = "Please enter both your name and a message.";
            statusEl.className = "form-status error-message";
        }
        return;
    }

    if (submitBtn) {
        submitBtn.disabled = true;
    }

    try {
        const response = await fetch("/api/comments", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
            },
            body: JSON.stringify({ name, message }),
        });

        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
            if (statusEl) {
                statusEl.textContent = data.error || "Could not post comment.";
                statusEl.className = "form-status error-message";
            }
            return;
        }

        form.reset();
        await loadComments();
    } catch (error) {
        if (statusEl) {
            statusEl.textContent = "Network error while posting comment.";
            statusEl.className = "form-status error-message";
        }
    } finally {
        if (submitBtn) {
            submitBtn.disabled = false;
        }
    }
}

document.addEventListener("DOMContentLoaded", () => {
    const boardForm = document.getElementById("board-comment-form");
    if (boardForm) {
        boardForm.addEventListener("submit", postComment);
    }
    loadComments();
});
