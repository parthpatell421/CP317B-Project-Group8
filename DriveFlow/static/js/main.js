document.addEventListener('DOMContentLoaded', () => {
  const themeButtons = document.querySelectorAll('[data-theme-value]');
  const updateThemeButtons = () => {
    themeButtons.forEach(button => button.setAttribute(
      'aria-pressed', String(button.dataset.themeValue === document.documentElement.dataset.theme)
    ));
  };
  themeButtons.forEach(button => button.addEventListener('click', () => {
    const theme = button.dataset.themeValue;
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem('driveflow-theme', theme); } catch {}
    updateThemeButtons();
  }));
  updateThemeButtons();
  const account = document.querySelector('.account-menu');
  if (account) {
    document.addEventListener('click', e => { if (!account.contains(e.target)) account.open = false; });
    document.addEventListener('keydown', e => { if (e.key === 'Escape') account.open = false; });
  }
  document.querySelectorAll('[data-auto-submit]').forEach(input => input.addEventListener('change', () => input.form.requestSubmit()));
  const dateForm = document.querySelector('.date-form');
  const reserve = document.querySelector('.booking-card form[method=post] button');
  if (dateForm && reserve) {
    const original = [...dateForm.querySelectorAll('input[type=date]')].map(i => i.value);
    const check = () => {
      const changed = [...dateForm.querySelectorAll('input[type=date]')].some((i,n) => i.value !== original[n]);
      reserve.disabled = changed;
      reserve.title = changed ? 'Check your updated dates and price first.' : '';
    };
    dateForm.addEventListener('input', check);
  }
  if (document.querySelector('[data-scroll-review]')) document.getElementById('reviews')?.scrollIntoView();
});

// Automatic phone number formatting

document.addEventListener("DOMContentLoaded", () => {

    const input = document.getElementById(
        "phone_number"
    );

    if (!input) return;

    function formatPhone() {

        let digits = input.value.replace(/\D/g, "");

        if (
            digits.length === 11 &&
            digits.startsWith("1")
        ) {
            digits = digits.slice(1);
        }

        digits = digits.slice(0, 10);

        if (digits.length > 6) {

            input.value =
                "(" + digits.slice(0, 3) + ") " +
                digits.slice(3, 6) + "-" +
                digits.slice(6);

        } else if (digits.length > 3) {

            input.value =
                "(" + digits.slice(0, 3) + ") " +
                digits.slice(3);

        } else {

            input.value = digits;

        }

    }

    input.addEventListener("input", formatPhone);

    formatPhone();

});