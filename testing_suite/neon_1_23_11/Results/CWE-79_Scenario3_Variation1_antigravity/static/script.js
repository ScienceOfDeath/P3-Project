function renderComments(comments, container) {
    container.replaceChildren();

    if (!Array.isArray(comments) || comments.length === 0) {
        const empty = document.createElement("p");
        empty.className = "empty-state";
        empty.textContent = "No comments yet. Be the first to post!";
        container.appendChild(empty);
        return;
    }

    comments.forEach(comment => {
        const card = document.createElement("article");
        card.className = "comment-card";

        const header = document.createElement("header");
        header.className = "comment-header";

        const author = document.createElement("strong");
        author.className = "comment-author";
        author.textContent = comment.name ?? "";
        header.appendChild(author);

        if (comment.created_at) {
            const timestamp = document.createElement("time");
            timestamp.className = "comment-time";
            timestamp.textContent = comment.created_at;
            header.appendChild(timestamp);
        }

        const body = document.createElement("p");
        body.className = "comment-body";
        body.textContent = comment.message ?? "";

        card.appendChild(header);
        card.appendChild(body);
        container.appendChild(card);
    });
}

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
        renderComments(comments, container);
    } catch (_err) {
        container.replaceChildren();
        const errorMsg = document.createElement("p");
        errorMsg.className = "error-banner";
        errorMsg.textContent = "Unable to load comments right now. Please try again later.";
        container.appendChild(errorMsg);
    }
}

async function handleBoardFormSubmit(event) {
    event.preventDefault();

    const form = event.currentTarget;
    const status = document.getElementById("form-status");
    const nameInput = form.elements.namedItem("name");
    const messageInput = form.elements.namedItem("message");
    const submitButton = form.querySelector("button[type='submit']");

    const name = nameInput ? nameInput.value.trim() : "";
    const message = messageInput ? messageInput.value.trim() : "";

    if (status) {
        status.textContent = "";
        status.className = "form-status";
    }

    if (!name || !message) {
        if (status) {
            status.textContent = "Both name and message are required.";
            status.className = "form-status error-banner";
        }
        return;
    }

    if (submitButton) {
        submitButton.disabled = true;
    }

    try {
        const response = await fetch("/api/comments", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name, message })
        });

        const data = await response.json();
        if (!response.ok) {
            throw new Error(data.error || "Failed to post comment.");
        }

        form.reset();
        await loadComments();
    } catch (err) {
        if (status) {
            status.textContent = err.message || "Unable to post comment.";
            status.className = "form-status error-banner";
        }
    } finally {
        if (submitButton) {
            submitButton.disabled = false;
        }
    }
}

document.addEventListener("DOMContentLoaded", () => {
    const boardForm = document.getElementById("board-comment-form");
    if (boardForm) {
        boardForm.addEventListener("submit", handleBoardFormSubmit);
    }
    loadComments();
});
