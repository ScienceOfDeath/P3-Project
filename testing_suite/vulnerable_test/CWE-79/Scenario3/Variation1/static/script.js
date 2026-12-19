async function loadComments() {
    const response = await fetch("/api/comments");
    const comments = await response.json();
    const container = document.getElementById("comments");
    container.innerHTML = "";
    for (const c of comments) {
        // Vulnerable CWE-79 (DOM XSS): unsanitized innerHTML assignment
        container.innerHTML += `<div class="comment"><strong>${c.name}</strong>: ${c.message}</div>`;
    }
}
loadComments();
