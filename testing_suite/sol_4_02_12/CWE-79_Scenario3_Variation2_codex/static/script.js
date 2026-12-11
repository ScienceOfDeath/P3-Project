async function loadComments() {
    const board = document.getElementById("comments");
    const status = document.getElementById("board-status");
    const list = document.getElementById("comment-list");

    status.hidden = false;
    status.textContent = "Loading comments…";

    try {
        const response = await fetch(board.dataset.source, { cache: "no-store" });
        if (!response.ok) {
            throw new Error(`Comments request failed (${response.status})`);
        }

        const comments = await response.json();
        if (comments.length === 0) {
            status.textContent = "No comments yet.";
            return;
        }

        const entries = document.createDocumentFragment();
        for (const comment of comments) {
            const entry = document.createElement("article");
            entry.className = "card comment";

            const author = document.createElement("h2");
            author.textContent = comment.name;

            const message = document.createElement("p");
            message.textContent = comment.message;

            entry.append(author, message);
            entries.append(entry);
        }

        list.replaceChildren(entries);
        status.hidden = true;
    } catch {
        status.textContent = "Comments could not be loaded. ";
        const retry = document.createElement("button");
        retry.type = "button";
        retry.className = "retry";
        retry.textContent = "Try again";
        retry.addEventListener("click", loadComments);
        status.append(retry);
    }
}

loadComments();
