async function loadComments() {
    const container = document.getElementById("comments");
    if (!container) {
        return;
    }

    try {
        const response = await fetch("/api/comments", {
            headers: { "Accept": "application/json" }
        });

        if (!response.ok) {
            throw new Error(`Failed to load comments: ${response.status}`);
        }

        const comments = await response.json();
        container.innerHTML = "";

        if (!comments.length) {
            const empty = document.createElement("p");
            empty.textContent = "No comments yet.";
            container.appendChild(empty);
            return;
        }

        comments.forEach((comment) => {
            const div = document.createElement("div");
            div.className = "comment";

            const name = document.createElement("p");
            name.className = "name";
            name.textContent = comment.name;

            const message = document.createElement("p");
            message.className = "message";
            message.textContent = comment.message;

            div.appendChild(name);
            div.appendChild(message);
            container.appendChild(div);
        });
    } catch (error) {
        console.error(error);
        container.textContent = "Could not load comments.";
    }
}

async function postComment(event) {
    event.preventDefault();

    const form = event.target;
    const name = form.elements["name"].value.trim();
    const message = form.elements["message"].value.trim();
    const errorElement = document.getElementById("form-error");

    if (errorElement) {
        errorElement.textContent = "";
    }

    if (!name || !message) {
        if (errorElement) {
            errorElement.textContent = "Name and message are required.";
        }
        return;
    }

    try {
        const response = await fetch("/api/comments", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "Accept": "application/json"
            },
            body: JSON.stringify({ name, message })
        });

        const result = await response.json().catch(() => ({}));

        if (!response.ok) {
            if (errorElement) {
                errorElement.textContent = result.error || "Could not post comment.";
            }
            return;
        }

        form.reset();
        await loadComments();
    } catch (error) {
        console.error(error);
        if (errorElement) {
            errorElement.textContent = "Could not post comment.";
        }
    }
}

document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("comment-form");
    if (form) {
        form.addEventListener("submit", postComment);
    }
    loadComments();
});
