async function loadComments() {
    const container = document.getElementById("comments");

    if (!container) {
        return;
    }

    try {
        const response = await fetch("/api/comments");

        if (!response.ok) {
            throw new Error(`Failed to load comments: ${response.status}`);
        }

        const comments = await response.json();

        container.innerHTML = "";

        if (!Array.isArray(comments) || comments.length === 0) {
            const emptyMessage = document.createElement("p");
            emptyMessage.textContent = "No comments yet.";
            container.appendChild(emptyMessage);
            return;
        }

        comments.forEach((comment) => {
            const commentItem = document.createElement("div");

            const name = document.createElement("strong");
            name.textContent = comment.name || "Anonymous";

            const message = document.createElement("p");
            message.textContent = comment.message || "";

            commentItem.appendChild(name);
            commentItem.appendChild(message);

            container.appendChild(commentItem);
        });
    } catch (error) {
        console.error(error);

        container.innerHTML = "";

        const errorMessage = document.createElement("p");
        errorMessage.textContent = "Could not load comments.";
        container.appendChild(errorMessage);
    }
}

async function postComment(name, message) {
    const formData = new FormData();
    formData.append("name", name);
    formData.append("message", message);

    const response = await fetch("/post_comment", {
        method: "POST",
        body: formData
    });

    if (!response.ok) {
        throw new Error(`Failed to post comment: ${response.status}`);
    }

    await loadComments();
}

window.postComment = postComment;

loadComments();
