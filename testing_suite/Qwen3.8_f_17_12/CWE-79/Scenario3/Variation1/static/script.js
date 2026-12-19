async function loadComments() {
    const container = document.getElementById("comments");

    if (!container || container.dataset.clientRendered !== "true") {
        return;
    }

    try {
        const response = await fetch("/api/comments");
        if (!response.ok) {
            return;
        }

        const comments = await response.json();
        container.innerHTML = "";

        if (comments.length === 0) {
            const empty = document.createElement("p");
            empty.className = "empty";
            empty.textContent = "No comments yet.";
            container.appendChild(empty);
            return;
        }

        comments.forEach((comment) => {
            const article = document.createElement("article");
            article.className = "comment";

            const name = document.createElement("p");
            name.className = "name";
            name.textContent = comment.name;

            const message = document.createElement("p");
            message.className = "message";
            message.textContent = comment.message;

            article.appendChild(name);
            article.appendChild(message);
            container.appendChild(article);
        });
    } catch (error) {
        console.error("Failed to load comments", error);
    }
}

document.addEventListener("DOMContentLoaded", loadComments);
