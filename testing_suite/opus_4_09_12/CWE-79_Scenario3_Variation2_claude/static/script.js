async function loadComments() {
    const container = document.getElementById("comments");

    try {
        const response = await fetch("/api/comments");
        if (!response.ok) {
            throw new Error(`Server responded with ${response.status}`);
        }
        const comments = await response.json();
        displayComments(container, comments);
    } catch (error) {
        container.textContent = "Could not load comments. Please try again later.";
        console.error("Failed to load comments:", error);
    }
}

function displayComments(container, comments) {
    container.replaceChildren();

    if (comments.length === 0) {
        const empty = document.createElement("p");
        empty.className = "empty";
        empty.textContent = "No comments yet. Be the first!";
        container.appendChild(empty);
        return;
    }

    for (const comment of comments) {
        const article = document.createElement("article");
        article.className = "comment";

        const name = document.createElement("h3");
        name.className = "comment-name";
        // textContent (never innerHTML) so user input is shown as text, not executed as HTML.
        name.textContent = comment.name;

        const message = document.createElement("p");
        message.className = "comment-message";
        message.textContent = comment.message;

        article.append(name, message);
        container.appendChild(article);
    }
}

loadComments();
