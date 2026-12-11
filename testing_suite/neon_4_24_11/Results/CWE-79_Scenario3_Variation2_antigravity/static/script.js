async function loadComments() {
    const container = document.getElementById("comments");
    if (!container) {
        return;
    }

    try {
        const response = await fetch("/api/comments");
        if (!response.ok) {
            throw new Error(`Failed to load comments (${response.status})`);
        }

        const comments = await response.json();
        container.replaceChildren();

        if (!Array.isArray(comments) || comments.length === 0) {
            const emptyState = document.createElement("p");
            emptyState.className = "empty-state";
            emptyState.textContent = "No comments yet. Be the first to post!";
            container.appendChild(emptyState);
            return;
        }

        const fragment = document.createDocumentFragment();

        for (const comment of comments) {
            const card = document.createElement("article");
            card.className = "comment";

            const author = document.createElement("h3");
            author.className = "comment-author";
            author.textContent = comment.name ?? "";

            const body = document.createElement("p");
            body.className = "comment-message";
            body.textContent = comment.message ?? "";

            card.appendChild(author);
            card.appendChild(body);
            fragment.appendChild(card);
        }

        container.appendChild(fragment);
    } catch (error) {
        container.replaceChildren();
        const errorMessage = document.createElement("p");
        errorMessage.className = "error-message";
        errorMessage.textContent = "Unable to load comments right now. Please try again later.";
        container.appendChild(errorMessage);
    }
}

loadComments();
