async function loadComments() {
    const container = document.getElementById("comments");
    if (!container) {
        return;
    }

    try {
        const response = await fetch("/api/comments", {
            headers: {
                "Accept": "application/json",
            },
        });

        if (!response.ok) {
            return;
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
            const div = document.createElement("div");
            div.className = "comment";

            const name = document.createElement("p");
            name.className = "name";
            name.textContent = comment.name;

            const message = document.createElement("p");
            message.className = "message";
            message.textContent = comment.message;

            div.appendChild(name);
            div.appendChild(message);
            container.appendChild(div);
        });
    } catch (error) {
        console.error("Failed to load comments:", error);
    }
}

loadComments();
