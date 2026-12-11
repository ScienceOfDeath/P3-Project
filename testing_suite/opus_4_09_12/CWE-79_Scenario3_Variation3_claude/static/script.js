function formatTimestamp(value) {
    // SQLite CURRENT_TIMESTAMP is UTC in "YYYY-MM-DD HH:MM:SS" form.
    const date = new Date(value.replace(" ", "T") + "Z");
    return isNaN(date) ? value : date.toLocaleString();
}

function showStatus(container, text) {
    const p = document.createElement("p");
    p.className = "status";
    p.textContent = text;
    container.replaceChildren(p);
}

function renderComment(comment) {
    // Build with textContent only -- user input is never parsed as HTML (prevents XSS).
    const article = document.createElement("article");
    article.className = "comment";

    const header = document.createElement("header");
    const name = document.createElement("strong");
    name.textContent = comment.name;
    const time = document.createElement("time");
    time.dateTime = comment.created_at;
    time.textContent = formatTimestamp(comment.created_at);
    header.append(name, " · ", time);

    const message = document.createElement("p");
    message.textContent = comment.message;

    article.append(header, message);
    return article;
}

async function loadComments() {
    const container = document.getElementById("comments");
    try {
        const response = await fetch(container.dataset.apiUrl);
        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`);
        }
        const comments = await response.json();
        if (comments.length === 0) {
            showStatus(container, "No comments yet. Be the first!");
            return;
        }
        container.replaceChildren(...comments.map(renderComment));
    } catch (err) {
        console.error("Failed to load comments:", err);
        showStatus(container, "Could not load comments. Please try again later.");
    }
}

loadComments();
