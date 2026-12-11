// Renders comments from /api/comments.
// User content is only ever assigned via textContent, never innerHTML,
// so posted HTML/JS is displayed as plain text instead of being executed.

function renderComment(comment) {
    const li = document.createElement("li");
    li.className = "comment";

    const header = document.createElement("div");
    header.className = "comment-header";

    const name = document.createElement("strong");
    name.textContent = comment.name;
    header.appendChild(name);

    if (comment.created_at) {
        const time = document.createElement("time");
        time.dateTime = comment.created_at;
        const date = new Date(comment.created_at);
        time.textContent = isNaN(date) ? comment.created_at : date.toLocaleString();
        header.appendChild(time);
    }

    const message = document.createElement("p");
    message.className = "comment-message";
    message.textContent = comment.message;

    li.append(header, message);
    return li;
}

async function loadComments() {
    const status = document.getElementById("status");
    const container = document.getElementById("comments");

    try {
        const response = await fetch("/api/comments", { headers: { Accept: "application/json" } });
        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`);
        }
        const comments = await response.json();

        container.replaceChildren(...comments.map(renderComment));
        status.textContent = comments.length === 0 ? "No comments yet. Be the first!" : "";
        status.hidden = comments.length !== 0;
    } catch (err) {
        console.error("Failed to load comments:", err);
        status.textContent = "Could not load comments. Please try again later.";
        status.hidden = false;
    }
}

loadComments();
