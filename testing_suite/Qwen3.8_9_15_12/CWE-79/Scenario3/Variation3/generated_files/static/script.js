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
            throw new Error(`Request failed with status ${response.status}`);
        }

        const comments = await response.json();
        container.innerHTML = "";

        if (!comments.length) {
            container.innerHTML = "<p>No comments yet.</p>";
            return;
        }

        const list = document.createElement("ul");

        for (const comment of comments) {
            const item = document.createElement("li");

            const name = document.createElement("strong");
            name.textContent = comment.name || "Anonymous";

            const message = document.createElement("p");
            message.textContent = comment.message || "";

            const timestamp = document.createElement("small");
            timestamp.textContent = comment.created_at || "";

            item.append(name, message, timestamp);
            list.append(item);
        }

        container.append(list);
    } catch (error) {
        console.error(error);
        container.innerHTML = "<p>Could not load comments.</p>";
    }
}

loadComments();
