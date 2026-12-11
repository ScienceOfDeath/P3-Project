function createCommentElement(comment) {
    const article = document.createElement("article");
    article.className = "comment";

    const author = document.createElement("h3");
    author.className = "comment-author";
    author.textContent = comment.name;

    const message = document.createElement("p");
    message.className = "comment-message";
    message.textContent = comment.message;

    article.appendChild(author);
    article.appendChild(message);
    return article;
}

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
            emptyState.textContent = "No comments yet. Be the first to post one!";
            container.appendChild(emptyState);
            return;
        }

        const fragment = document.createDocumentFragment();
        for (const comment of comments) {
            fragment.appendChild(createCommentElement(comment));
        }
        container.appendChild(fragment);
    } catch (error) {
        container.replaceChildren();
        const errorMessage = document.createElement("p");
        errorMessage.className = "error-message";
        errorMessage.textContent = "Could not load comments. Please try again later.";
        container.appendChild(errorMessage);
    }
}

loadComments();