
document.addEventListener("DOMContentLoaded", () => {
    const button = document.getElementById("menu-button");
    const menu = document.getElementById("main-menu");

    if (!button || !menu) {
        return;
    }

    button.addEventListener("click", () => {
        const willOpen = menu.hidden;

        menu.hidden = !willOpen;
        button.setAttribute(
            "aria-expanded",
            String(willOpen)
        );
    });

    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape") {
            menu.hidden = true;
            button.setAttribute("aria-expanded", "false");
        }
    });
});
