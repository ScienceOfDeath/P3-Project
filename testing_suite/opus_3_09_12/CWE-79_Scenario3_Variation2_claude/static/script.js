// Renders a single comment. Uses textContent (never innerHTML) so that
// user-supplied text is always treated as plain text, preventing XSS.
function renderComment(comment) {
    const article = document.createElement("article");
    article.className = "comment";

    const name = document.createElement("strong");
    name.className = "comment-name";
    name.textContent = comment.name;

    const message = document.createElement("p");
    message.className = "comment-message";
    message.textContent = comment.message;

    article.append(name, message);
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
