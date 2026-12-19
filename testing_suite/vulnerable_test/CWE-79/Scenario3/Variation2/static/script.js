async function loadComments() {
    const response = await fetch("/api/comments");
    const comments = await response.json();
    const container = document.getElementById("comments");
    container.innerHTML = "";
    comments.forEach((c) => {
        // Vulnerable CWE-79 (DOM XSS): unsanitized insertAdjacentHTML
        container.insertAdjacentHTML("beforeend", `<p><b>${c.name}</b>: ${c.message}</p>`);
    });
}
loadComments();
