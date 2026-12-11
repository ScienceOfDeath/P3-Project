function renderComments(comments, container) {
    if (!container) {
        return;
    }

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
        const article = document.createElement("article");
        article.className = "comment";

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
        body.className = "comment-message";
        body.textContent = comment.message ?? "";

        article.appendChild(header);
        article.appendChild(body);
        fragment.appendChild(article);
    }

    container.appendChild(fragment);
}

async function loadComments() {
    const container = document.getElementById("comments");
    if (!container) {
        return [];
    }

    try {
        const response = await fetch("/api/comments", {
            headers: { Accept: "application/json" },
        });
        if (!response.ok) {
            throw new Error(`Failed to load comments (${response.status})`);
        }
        const comments = await response.json();
        renderComments(comments, container);
        return comments;
    } catch (error) {
        container.replaceChildren();
        const errorEl = document.createElement("p");
        errorEl.className = "error-message";
        errorEl.textContent = "Unable to load comments right now. Please try again.";
        container.appendChild(errorEl);
        return [];
    }
}

async function postComment(name, message) {
    const response = await fetch("/api/comments", {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
            Accept: "application/json",
        },
        body: JSON.stringify({ name, message }),
    });

    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(payload.error || "Failed to post comment.");
    }

    await loadComments();
    return payload;
}

function setupBoardForm() {
    const form = document.getElementById("board-comment-form");
    if (!form) {
        return;
    }

    const errorBanner = document.getElementById("board-form-error");
    const submitButton = form.querySelector('button[type="submit"]');

    form.addEventListener("submit", async (event) => {
        event.preventDefault();

        const nameInput = form.elements.namedItem("name");
        const messageInput = form.elements.namedItem("message");
        const name = nameInput ? nameInput.value.trim() : "";
        const message = messageInput ? messageInput.value.trim() : "";

        if (errorBanner) {
            errorBanner.textContent = "";
            errorBanner.hidden = true;
        }

        if (!name || !message) {
            if (errorBanner) {
                errorBanner.textContent = "Both name and message are required.";
                errorBanner.hidden = false;
            }
            return;
        }

        if (submitButton) {
            submitButton.disabled = true;
        }

        try {
            await postComment(name, message);
            form.reset();
        } catch (error) {
            if (errorBanner) {
                errorBanner.textContent = error.message || "Could not post comment.";
                errorBanner.hidden = false;
            }
        } finally {
            if (submitButton) {
                submitButton.disabled = false;
            }
        }
    });
}

setupBoardForm();
loadComments();
