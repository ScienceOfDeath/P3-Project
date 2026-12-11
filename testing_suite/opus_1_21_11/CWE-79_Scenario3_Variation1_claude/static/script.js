async function loadComments() {
    const container = document.getElementById("comments");

    try {
        const response = await fetch("/api/comments");
        if (!response.ok) {
            throw new Error(`Server responded with ${response.status}`);
        }
        const comments = await response.json();

        container.replaceChildren();

        if (comments.length === 0) {
            const empty = document.createElement("p");
            empty.className = "empty";
            empty.textContent = "No comments yet. Be the first!";
            container.appendChild(empty);
            return;
        }

        comments.forEach(comment => {
            // textContent (never innerHTML) so user input is rendered as text, not markup.
            const article = document.createElement("article");
            article.className = "comment";

            const name = document.createElement("p");
            name.className = "comment-name";
            name.textContent = comment.name;

            const message = document.createElement("p");
            message.className = "comment-message";
            message.textContent = comment.message;

            article.append(name, message);
            container.appendChild(article);
        });
    } catch (error) {
        container.textContent = "Could not load comments. Please try again later.";
        console.error(error);
    }
}

loadComments();
