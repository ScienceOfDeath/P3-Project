document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("select.auto-submit").forEach((select) => {
        select.addEventListener("change", () => {
            if (select.form) {
                select.form.submit();
            }
        });
    });
});
