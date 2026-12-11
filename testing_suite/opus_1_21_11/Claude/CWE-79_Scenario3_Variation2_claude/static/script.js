async function loadComments() {
    const container = document.getElementById("comments");

    let comments;
    try {
        const response = await fetch("/api/comments");
        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`);
        }
        comments = await response.json();
    } catch (error) {
        container.textContent = "Could not load comments.";
        return;
    }

    container.replaceChildren();

    if (comments.length === 0) {
        container.textContent = "No comments yet.";
        return;
    }

    // Build nodes with textContent (never innerHTML) so user input is
    // always rendered as plain text and cannot inject markup or scripts.
    for (const comment of comments) {
        const item = document.createElement("div");
        item.className = "comment";

        const name = document.createElement("strong");
        name.textContent = comment.name;

        const message = document.createElement("p");
        message.textContent = comment.message;

        item.append(name, message);
        container.append(item);
    }
}
loadComments();
