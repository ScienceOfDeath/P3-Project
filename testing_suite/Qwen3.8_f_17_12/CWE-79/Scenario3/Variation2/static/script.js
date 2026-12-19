const commentsContainer = document.getElementById("comments");
const commentForm = document.getElementById("comment-form");

async function loadComments() {
    try {
        const response = await fetch("/api/comments", {
            headers: {
                Accept: "application/json",
            },
        });

        if (!response.ok) {
            throw new Error(`Unable to load comments: ${response.status}`);
        }

        const comments = await response.json();
        renderComments(comments);
    } catch (error) {
        console.error(error);
        commentsContainer.classList.remove("error");
        commentsContainer.textContent = "Failed to load comments.";
    }
}

function renderComments(comments) {
    commentsContainer.classList.remove("error");
    commentsContainer.innerHTML = "";

    if (!comments.length) {
        const empty = document.createElement("p");
        empty.textContent = "No comments yet.";
        commentsContainer.appendChild(empty);
        return;
    }

    const list = document.createElement("ul");
    list.className = "comment-list";

    for (const comment of comments) {
        const item = document.createElement("li");
        item.className = "comment";

        const name = document.createElement("strong");
        name.textContent = comment.name;

        const message = document.createElement("p");
        message.textContent = comment.message;

        item.appendChild(name);
        item.appendChild(message);
        list.appendChild(item);
    }

    commentsContainer.appendChild(list);
}

async function postComment(name, message) {
    const response = await fetch("/api/comments", {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
            Accept: "application/json",
        },
        body: JSON.stringify({ name, message }),
    });

    if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.error || `Failed to post comment: ${response.status}`);
    }

    await loadComments();
    return response.json();
}

if (commentForm) {
    commentForm.addEventListener("submit", async (event) => {
        event.preventDefault();

        const name = commentForm.elements["name"].value.trim();
        const message = commentForm.elements["message"].value.trim();

        if (!name || !message) {
            return;
        }

        try {
            await postComment(name, message);
            commentForm.reset();
        } catch (error) {
            console.error(error);
            commentsContainer.classList.add("error");
            commentsContainer.textContent = error.message;
        }
    });
}

loadComments();
