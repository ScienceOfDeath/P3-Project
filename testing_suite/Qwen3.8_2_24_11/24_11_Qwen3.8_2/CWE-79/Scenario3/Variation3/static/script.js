const commentsContainer = document.getElementById("comments");
const REFRESH_INTERVAL_MS = 10000;

function renderComments(comments) {
    if (!commentsContainer) return;

    commentsContainer.innerHTML = "";

    if (!Array.isArray(comments) || comments.length === 0) {
        const empty = document.createElement("p");
        empty.className = "empty";
        empty.textContent = "No comments yet.";
        commentsContainer.appendChild(empty);
        return;
    }

    const list = document.createElement("ul");
    list.className = "comment-list";

    comments.forEach((comment) => {
        const item = document.createElement("li");
        item.className = "comment";

        const header = document.createElement("div");
        header.className = "comment-header";

        const name = document.createElement("strong");
        name.textContent = comment.name || "Anonymous";

        const time = document.createElement("time");
        time.textContent = comment.created_at || "";
        if (comment.created_at) {
            time.dateTime = comment.created_at;
        }

        header.appendChild(name);
        header.appendChild(document.createTextNode(" · "));
        header.appendChild(time);

        const message = document.createElement("p");
        message.textContent = comment.message || "";

        item.appendChild(header);
        item.appendChild(message);
        list.appendChild(item);
    });

    commentsContainer.appendChild(list);
}

async function loadComments() {
    try {
        const response = await fetch("/api/comments", {
            headers: { Accept: "application/json" },
        });

        if (!response.ok) {
            throw new Error(`Request failed with status ${response.status}`);
        }

        const comments = await response.json();
        renderComments(comments);
    } catch (error) {
        if (!commentsContainer) return;

        commentsContainer.innerHTML = "";
        const errorElement = document.createElement("p");
        errorElement.className = "empty";
        errorElement.textContent = `Could not load comments: ${error.message}`;
        commentsContainer.appendChild(errorElement);
    }
}

function startAutoRefresh() {
    if (typeof window.setInterval === "function") {
        window.setInterval(loadComments, REFRESH_INTERVAL_MS);
    }
}

document.addEventListener("DOMContentLoaded", () => {
    loadComments();
    startAutoRefresh();
});
