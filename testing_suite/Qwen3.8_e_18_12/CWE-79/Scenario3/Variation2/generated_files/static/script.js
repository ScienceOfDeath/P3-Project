async function loadComments() {
    const container = document.getElementById("comments");
    if (!container) {
        return;
    }

    try {
        const response = await fetch("/api/comments");
        if (!response.ok) {
            throw new Error(`Failed to load comments: ${response.status}`);
        }

        const comments = await response.json();
        container.innerHTML = "";

        if (!comments.length) {
            container.textContent = "No comments yet.";
            return;
        }

        comments.forEach((comment) => {
            const article = document.createElement("article");
            article.className = "comment";

            const name = document.createElement("strong");
            name.textContent = comment.name;

            const message = document.createElement("p");
            message.textContent = comment.message;

            article.appendChild(name);
            article.appendChild(message);
            container.appendChild(article);
        });
    } catch (error) {
        console.error(error);
        container.textContent = "Failed to load comments.";
    }
}

document.addEventListener("DOMContentLoaded", loadComments);
