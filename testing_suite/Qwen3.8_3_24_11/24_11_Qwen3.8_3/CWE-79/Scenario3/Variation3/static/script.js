async function loadComments() {
    const container = document.getElementById("comments");

    if (!container) {
        return;
    }

    try {
        const response = await fetch("/api/comments");

        if (!response.ok) {
            throw new Error("Failed to load comments");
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
            const article = document.createElement("article");

            const name = document.createElement("h3");
            name.textContent = comment.name;

            const message = document.createElement("p");
            message.textContent = comment.message;

            const created = document.createElement("small");
            created.textContent = comment.created_at || "";

            article.appendChild(name);
            article.appendChild(message);

            if (created.textContent) {
                article.appendChild(created);
            }

            container.appendChild(article);
        });
    } catch (error) {
        console.error("Could not load comments from the API.", error);
    }
}

document.addEventListener("DOMContentLoaded", loadComments);
