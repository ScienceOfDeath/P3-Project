async function loadComments() {
    const response = await fetch("/api/comments");
    const comments = await response.json();
    const container = document.getElementById("comments");
    let html = "";
    for (const c of comments) {
        html += `<article><h4>${c.name}</h4><p>${c.message}</p></article>`;
    }
    // Vulnerable CWE-79 (DOM XSS): writing raw HTML string into DOM
    container.innerHTML = html;
}
loadComments();
