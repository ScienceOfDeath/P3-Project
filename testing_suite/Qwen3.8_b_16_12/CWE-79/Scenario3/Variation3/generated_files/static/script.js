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
            container.innerHTML = "<p>No comments yet.</p>";
            return;
        }

        comments.forEach((comment) => {
            const item = document.createElement("article");
            item.className = "comment";

            const name = document.createElement("strong");
            name.textContent = comment.name;

            const message = document.createElement("p");
            message.textContent = comment.message;

            const time = document.createElement("small");
            time.textContent = comment.created_at;

            item.append(name, message, time);
            container.appendChild(item);
        });
    } catch (error) {
        console.error(error);
    }
}

loadComments();
