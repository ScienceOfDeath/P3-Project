async function loadComments() {
    const container = document.getElementById("comments");

    try {
        const response = await fetch("/api/comments");

        if (!response.ok) {
            throw new Error(`Unable to load comments: ${response.status}`);
        }

        const comments = await response.json();
        container.innerHTML = "";

        if (!comments.length) {
            const empty = document.createElement("p");
            empty.className = "empty";
            empty.textContent = "No comments yet.";
            container.appendChild(empty);
            return;
        }

        comments.forEach((comment) => {
            container.appendChild(createCommentElement(comment));
        });
    } catch (error) {
        container.innerHTML = "";
        const message = document.createElement("p");
        message.className = "error";
        message.textContent = error.message;
        container.appendChild(message);
    }
}

function createCommentElement(comment) {
    const article = document.createElement("article");

    const name = document.createElement("strong");
    name.textContent = comment.name;

    const message = document.createElement("p");
    message.textContent = comment.message;

    article.appendChild(name);
    article.appendChild(message);

    return article;
}

function showFormError(message) {
    const errorElement = document.getElementById("form-error");
    if (!errorElement) return;

    errorElement.textContent = message;
    errorElement.hidden = false;
}

function clearFormError() {
    const errorElement = document.getElementById("form-error");
    if (!errorElement) return;

    errorElement.textContent = "";
    errorElement.hidden = true;
}

async function postComment(event) {
    event.preventDefault();

    const form = event.target;
    const formData = new FormData(form);
    const payload = {
        name: formData.get("name"),
        message: formData.get("message"),
    };

    try {
        const response = await fetch("/api/comments", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
            },
            body: JSON.stringify(payload),
        });

        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
            throw new Error(data.error || "Unable to post comment.");
        }

        form.reset();
        clearFormError();
        await loadComments();
    } catch (error) {
        if (error instanceof TypeError) {
            form.submit();
        } else {
            showFormError(error.message);
        }
    }
}

document.addEventListener("DOMContentLoaded", () => {
    const form = document.getElementById("comment-form");

    if (form) {
        form.addEventListener("submit", postComment);
    }

    loadComments();
});
