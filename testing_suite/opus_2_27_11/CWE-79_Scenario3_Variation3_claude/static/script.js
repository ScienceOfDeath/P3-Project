// Fetches comments from the API and renders them.
// User content is inserted with textContent only (never innerHTML),
// so a message like "<script>..." is shown as text instead of executed.
async function loadComments() {
    const container = document.getElementById("comments");
    const apiUrl = container.dataset.apiUrl || "/api/comments";

    try {
        const response = await fetch(apiUrl, { headers: { Accept: "application/json" } });
        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`);
        }
        const comments = await response.json();

        container.replaceChildren();

        if (comments.length === 0) {
            container.textContent = "No comments yet. Be the first!";
            return;
        }

        for (const comment of comments) {
            const article = document.createElement("article");
            article.className = "comment";

            const header = document.createElement("header");
            const name = document.createElement("strong");
            name.textContent = comment.name;
            header.appendChild(name);

            if (comment.created_at) {
                const time = document.createElement("time");
                time.dateTime = comment.created_at;
                time.textContent = new Date(comment.created_at).toLocaleString();
                header.append(" · ", time);
            }

            const message = document.createElement("p");
            message.textContent = comment.message;

            article.append(header, message);
            container.appendChild(article);
        }
    } catch (err) {
        container.textContent = "Could not load comments. Please try again later.";
        console.error("Failed to load comments:", err);
    }
}

loadComments();
