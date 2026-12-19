async function loadComments() {
    const commentsContainer = document.getElementById("comments");
    if (!commentsContainer) {
        return;
    }

    try {
        const response = await fetch("/api/comments", {
            headers: {
                Accept: "application/json",
            },
        });

        if (!response.ok) {
            throw new Error(`Request failed with status ${response.status}`);
        }

        const comments = await response.json();
        commentsContainer.innerHTML = "";

        if (!Array.isArray(comments) || comments.length === 0) {
            const empty = document.createElement("p");
            empty.textContent = "No comments yet.";
            commentsContainer.appendChild(empty);
            return;
        }

        const list = document.createElement("ul");
        list.className = "comment-list";

        for (const comment of comments) {
            const item = document.createElement("li");
            item.className = "comment";

            const name = document.createElement("strong");
            name.textContent = comment.name || "Anonymous";

            const message = document.createElement("p");
            message.textContent = comment.message || "";

            item.appendChild(name);
            item.appendChild(message);

            if (comment.created_at) {
                const time = document.createElement("time");
                time.dateTime = comment.created_at;
                time.textContent = new Date(comment.created_at).toLocaleString();
                item.appendChild(time);
            }

            list.appendChild(item);
        }

        commentsContainer.appendChild(list);
    } catch (error) {
        console.error(error);
        commentsContainer.innerHTML = "";

        const errorParagraph = document.createElement("p");
        errorParagraph.textContent = "Could not load comments.";
        commentsContainer.appendChild(errorParagraph);
    }
}

document.addEventListener("DOMContentLoaded", loadComments);
