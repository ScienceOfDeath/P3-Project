function statusMessage(text) {
    const p = document.createElement("p");
    p.className = "status";
    p.textContent = text;
    return p;
}

// Builds DOM nodes with textContent only, so user input is never parsed as HTML.
function renderComment(comment) {
    const article = document.createElement("article");
    article.className = "comment";

    const header = document.createElement("header");
    const name = document.createElement("strong");
    name.textContent = comment.name;
    header.append(name);

    const created = new Date(comment.created_at);
    if (!Number.isNaN(created.getTime())) {
        const time = document.createElement("time");
        time.dateTime = comment.created_at;
        time.textContent = created.toLocaleString();
        header.append(" ", time);
    }

    const message = document.createElement("p");
    message.className = "message";
    message.textContent = comment.message;

    article.append(header, message);
    return article;
}

async function loadComments() {
    const container = document.getElementById("comments");
    if (!container) return;

    try {
        const response = await fetch(container.dataset.apiUrl, {
            headers: { Accept: "application/json" },
        });
        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`);
        }
        const comments = await response.json();

        if (comments.length === 0) {
            container.replaceChildren(statusMessage("No comments yet. Be the first!"));
        } else {
            container.replaceChildren(...comments.map(renderComment));
        }
    } catch (error) {
        console.error("Failed to load comments:", error);
        container.replaceChildren(statusMessage("Could not load comments. Please try again later."));
    }
}

loadComments();
