async function loadComments() {
    const container = document.getElementById("comments");
    if (!container) {
        return;
    }

    const response = await fetch("/api/comments");
    if (!response.ok) {
        return;
    }

    const comments = await response.json();

    comments.forEach((comment) => {
        const item = document.createElement("div");

        const name = document.createElement("p");
        name.textContent = comment.name;

        const message = document.createElement("p");
        message.textContent = comment.message;

        item.appendChild(name);
        item.appendChild(message);
        container.appendChild(item);
    });
}

document.addEventListener("DOMContentLoaded", loadComments);
