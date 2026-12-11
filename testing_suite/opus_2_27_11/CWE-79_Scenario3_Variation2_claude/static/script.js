// Builds one comment element. User-supplied text is only ever assigned via
// textContent, never innerHTML, so posted markup is shown literally instead
// of being executed (prevents stored XSS).
function renderComment(comment) {
    const article = document.createElement("article");
    article.className = "comment";

    const author = document.createElement("strong");
    author.className = "comment-name";
    author.textContent = comment.name;

    const body = document.createElement("p");
    body.className = "comment-message";
    body.textContent = comment.message;

    article.append(author, body);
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
            throw new Error(`Server responded with ${response.status}`);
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
