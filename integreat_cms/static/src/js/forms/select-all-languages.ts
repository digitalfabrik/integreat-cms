/**
 * This file contains the functionality of the "Select all languages" checkbox,
 * which toggles all language checkboxes (e.g. for machine translations or push notifications).
 */

window.addEventListener("load", () => {
    document.getElementById("select-all-languages")?.addEventListener("change", ({ target }) => {
        document.querySelectorAll<HTMLInputElement>(".bulk-select-language").forEach((checkbox) => {
            checkbox.checked = (target as HTMLInputElement).checked;
        });
    });
});
