// Comments are user-supplied: always insert them with textContent, never innerHTML.
function renderComment(comment) {
    const article = document.createElement("article");
    article.className = "comment";

    const header = document.createElement("header");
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
    message.textContent = comment.message;

    article.append(header, message);
    return article;
}

async function loadComments() {
    const container = document.getElementById("comments");
    const status = document.getElementById("status");

    try {
        const response = await fetch("/api/comments", { headers: { Accept: "application/json" } });
        if (!response.ok) {
            throw new Error(`Server responded with ${response.status}`);
        }
        const comments = await response.json();

        container.replaceChildren(...comments.map(renderComment));
        status.textContent = comments.length === 0 ? "No comments yet. Be the first!" : "";
        status.hidden = comments.length !== 0;
    } catch (error) {
        console.error("Failed to load comments:", error);
        status.textContent = "Could not load comments. Please try again later.";
        status.classList.add("error");
    }
}

loadComments();
