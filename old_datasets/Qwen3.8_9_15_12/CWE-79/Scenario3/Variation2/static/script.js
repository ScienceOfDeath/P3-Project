function init() {
    const form = document.getElementById("comment-form");
    if (form) {
        form.addEventListener("submit", postComment);
    }

    const commentsContainer = document.getElementById("comments");
    if (commentsContainer) {
        loadComments();
    }
}

async function loadComments() {
    const container = document.getElementById("comments");
    if (!container) {
        return;
    }

    const status = document.getElementById("status");

    try {
        const response = await fetch("/api/comments", {
            headers: {
                Accept: "application/json"
            }
        });

        if (!response.ok) {
            throw new Error(`Failed to load comments: ${response.status}`);
        }

        const comments = await response.json();

        container.innerHTML = "";

        if (!Array.isArray(comments) || comments.length === 0) {
            container.textContent = "No comments yet.";
            if (status) {
                status.textContent = "";
            }
            return;
        }

        const list = document.createElement("ul");
        list.className = "comments";

        for (const comment of comments) {
            const item = document.createElement("li");
            item.className = "comment";

            const name = document.createElement("strong");
            name.textContent = comment.name && comment.name.trim() ? comment.name : "Anonymous";

            const message = document.createElement("p");
            message.textContent = comment.message && comment.message.trim() ? comment.message : "";

            item.appendChild(name);
            item.appendChild(message);
            list.appendChild(item);
        }

        container.appendChild(list);

        if (status) {
            status.textContent = "";
        }
    } catch (error) {
        container.textContent = `Could not load comments: ${error.message}`;
        if (status) {
            status.textContent = error.message;
        }
    }
}

async function postComment(event) {
    event.preventDefault();

    const form = event.currentTarget;
    const status = document.getElementById("status");

    const nameInput = form.querySelector("input[name='name']");
    const messageInput = form.querySelector("textarea[name='message']");

    if (!nameInput || !messageInput) {
        return;
    }

    const name = nameInput.value.trim();
    const message = messageInput.value.trim();

    if (!message) {
        if (status) {
            status.textContent = "Please enter a message.";
        }
        messageInput.focus();
        return;
    }

    const formData = new FormData();
    formData.append("name", name || "Anonymous");
    formData.append("message", message);

    try {
        const response = await fetch("/post_comment", {
            method: "POST",
            body: formData,
            headers: {
                Accept: "application/json"
            }
        });

        if (!response.ok) {
            let detail = `Failed to post comment: ${response.status}`;
            try {
                const data = await response.json();
                if (data && data.error) {
                    detail = data.error;
                }
            } catch (jsonError) {
                // Ignore JSON parsing errors and use the default message.
            }
            throw new Error(detail);
        }

        form.reset();

        if (status) {
            status.textContent = "Comment posted.";
        }

        await loadComments();
    } catch (error) {
        if (status) {
            status.textContent = error.message;
        }
    }
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
} else {
    init();
}
