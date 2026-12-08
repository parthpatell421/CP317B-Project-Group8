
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


// PHONE NUMBER FORMATTING

document.addEventListener("DOMContentLoaded", () => {

    const phoneInput = document.getElementById("phone_number");

    if (!phoneInput) {
        return;
    }

    function formatPhone() {

        let digits = phoneInput.value.replace(/\D/g, "");

        // Remove existing country code
        if (digits.length === 11 && digits.startsWith("1")) {
            digits = digits.slice(1);
        }

        digits = digits.slice(0, 10);

        if (digits.length > 6) {

            phoneInput.value =
                "(" + digits.slice(0, 3) + ") " +
                digits.slice(3, 6) + "-" +
                digits.slice(6);

        } else if (digits.length > 3) {

            phoneInput.value =
                "(" + digits.slice(0, 3) + ") " +
                digits.slice(3);

        } else {

            phoneInput.value = digits;

        }
    }

    phoneInput.addEventListener("input", formatPhone);

    formatPhone();

});

// ----------------------------------
// RESERVATION CANCELLATION COUNTDOWN
// ----------------------------------

document.addEventListener("DOMContentLoaded", () => {

    const countdowns = document.querySelectorAll(
        ".cancellation-countdown"
    );

    if (countdowns.length === 0) {
        return;
    }

    function updateCountdowns() {

        countdowns.forEach(countdown => {

            const now = Date.now();

            const deadline = Number(
                countdown.dataset.deadline
            );

            const pickup = Number(
                countdown.dataset.pickup
            );

            const status = countdown.dataset.status;

            const fee = countdown.dataset.fee;

            const heading = countdown.querySelector(
                ".countdown-heading"
            );

            const grid = countdown.querySelector(
                ".countdown-grid"
            );

            const message = countdown.querySelector(
                ".countdown-message"
            );

            countdown.classList.remove(
                "countdown-warning",
                "countdown-expired"
            );

            // Pickup time has already passed

            if (now >= pickup) {

                heading.textContent =
                    "Cancellation unavailable";

                message.textContent =
                    "The scheduled pickup time has passed.";

                grid.hidden = true;

                countdown.classList.add(
                    "countdown-expired"
                );

                const button = countdown.parentElement
                    .querySelector(".cancel-reservation-button");

                if (button) {
                    button.hidden = true;
                }

                return;
            }

            // Pending reservations are free to cancel

            if (status === "Pending") {

                heading.textContent =
                    "Free cancellation ends in";

                message.textContent =
                    "Unpaid reservations can be cancelled for free before pickup.";

                displayTime(grid, pickup - now);

                return;
            }

            // Standard membership

            if (deadline === 0) {

                heading.textContent =
                    "Cancellation fee applies";

                message.textContent =
                    "A " + fee +
                    " cancellation fee applies to this reservation.";

                grid.hidden = true;

                countdown.classList.add(
                    "countdown-expired"
                );

                return;
            }

            // Free cancellation period expired

            if (now > deadline) {

                heading.textContent =
                    "Free cancellation period has ended";

                message.textContent =
                    "You can still cancel for a " +
                    fee + " fee.";

                grid.hidden = true;

                countdown.classList.add(
                    "countdown-expired"
                );

                return;
            }

            // Free cancellation still available

            const remaining = deadline - now;

            heading.textContent =
                "Free cancellation ends in";

            message.textContent =
                "Cancel before this timer ends to avoid the cancellation fee.";

            // Less than 12 hours remaining

            if (remaining < 12 * 60 * 60 * 1000) {

                countdown.classList.add(
                    "countdown-warning"
                );

            }

            displayTime(grid, remaining);

        });

    }

    function displayTime(grid, remaining) {

        const seconds = Math.max(
            0,
            Math.floor(remaining / 1000)
        );

        const days = Math.floor(
            seconds / 86400
        );

        const hours = Math.floor(
            (seconds % 86400) / 3600
        );

        const minutes = Math.floor(
            (seconds % 3600) / 60
        );

        const remainingSeconds = seconds % 60;

        grid.querySelector(
            ".countdown-days"
        ).textContent = String(days).padStart(2, "0");

        grid.querySelector(
            ".countdown-hours"
        ).textContent = String(hours).padStart(2, "0");

        grid.querySelector(
            ".countdown-minutes"
        ).textContent = String(minutes).padStart(2, "0");

        grid.querySelector(
            ".countdown-seconds"
        ).textContent = String(remainingSeconds).padStart(2, "0");

        grid.hidden = false;

    }

    updateCountdowns();

    setInterval(updateCountdowns, 1000);

});