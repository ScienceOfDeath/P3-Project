async function loadComments() {
    const container = document.getElementById("comments");
    if (!container) {
        return;
    }

    try {
        const response = await fetch("/api/comments", {
            headers: { "Accept": "application/json" }
        });

        if (!response.ok) {
            throw new Error(`Failed to load comments: ${response.status}`);
        }

        const comments = await response.json();

        if (!Array.isArray(comments) || comments.length === 0) {
            container.innerHTML = "<p>No comments yet.</p>";
            return;
        }

        const list = document.createElement("ul");

        comments.forEach((comment) => {
            const item = document.createElement("li");

            const name = document.createElement("strong");
            name.textContent = comment.name || "Anonymous";

            const time = document.createElement("small");
            time.textContent = comment.created_at || "";

            const message = document.createElement("p");
            message.textContent = comment.message || "";

            item.appendChild(name);
            item.appendChild(time);
            item.appendChild(message);
            list.appendChild(item);
        });

        container.innerHTML = "";
        container.appendChild(list);
    } catch (error) {
        container.innerHTML = "<p>Could not load comments.</p>";
        console.error(error);
    }
}

document.addEventListener("DOMContentLoaded", function () {
    const container = document.getElementById("comments");
    if (container && container.dataset.autoLoad === "true") {
        loadComments();
    }
});

window.loadComments = loadComments;
