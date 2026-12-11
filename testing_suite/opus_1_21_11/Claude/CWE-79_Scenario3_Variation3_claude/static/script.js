function renderComment(comment) {
    const article = document.createElement("article");
    article.className = "comment";

    const header = document.createElement("header");
    const name = document.createElement("strong");
    name.textContent = comment.name;
    const time = document.createElement("time");
    time.dateTime = comment.created_at;
    time.textContent = new Date(comment.created_at).toLocaleString();
    header.append(name, " · ", time);

    const message = document.createElement("p");
    message.textContent = comment.message;

    article.append(header, message);
    return article;
}

function showStatus(container, text) {
    const p = document.createElement("p");
    p.className = "status";
    p.textContent = text;
    container.replaceChildren(p);
}

async function loadComments() {
    const container = document.getElementById("comments");
    try {
        const response = await fetch("/api/comments");
        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`);
        }
        const comments = await response.json();

        if (comments.length === 0) {
            showStatus(container, "No comments yet.");
            return;
        }
        container.replaceChildren(...comments.map(renderComment));
    } catch (err) {
        console.error("Failed to load comments:", err);
        showStatus(container, "Could not load comments. Please try again later.");
    }
}
loadComments();
