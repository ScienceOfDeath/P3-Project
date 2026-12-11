async function loadComments() {
    const container = document.getElementById("comments");

    if (!container) {
        return;
    }

    try {
        const response = await fetch("/api/comments");

        if (!response.ok) {
            return;
        }

        const comments = await response.json();
        container.innerHTML = "";

        if (!comments.length) {
            const empty = document.createElement("p");
            empty.className = "empty";
            empty.textContent = "No comments yet.";
            container.appendChild(empty);
            return;
        }

        comments.forEach((comment) => {
            const item = document.createElement("div");
            item.className = "comment";

            const name = document.createElement("strong");
            name.textContent = comment.name;

            const message = document.createElement("span");
            message.textContent = `: ${comment.message}`;

            item.appendChild(name);
            item.appendChild(message);

            container.appendChild(item);
        });
    } catch (error) {
        console.error("Failed to load comments:", error);
    }
}

loadComments();
