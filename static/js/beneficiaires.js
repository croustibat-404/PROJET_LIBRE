document.addEventListener("DOMContentLoaded", () => {
    const searchInput = document.getElementById("searchInput");
    const listContainer = document.getElementById("beneficiariesList");
    const countLabel = document.getElementById("beneficiaryCount");

    const modal = document.getElementById("addModal");
    const openModalBtn = document.getElementById("openModalBtn");
    const closeModalBtn = document.getElementById("closeModalBtn");
    const cancelModalBtn = document.getElementById("cancelModalBtn");
    const addForm = document.getElementById("addBeneficiaryForm");
    const formError = document.getElementById("beneficiaryFormError");

    function updateCount() {
        const rows = Array.from(listContainer.querySelectorAll(".beneficiary-row"));
        const visibleCount = rows.filter((row) => row.style.display !== "none").length;
        countLabel.textContent = `${visibleCount} bénéficiaire(s)`;
    }

    searchInput?.addEventListener("input", (e) => {
        const query = e.target.value.trim().toLowerCase();
        const rows = listContainer.querySelectorAll(".beneficiary-row");

        rows.forEach((row) => {
            const name = row.dataset.name || "";
            const ibanEnd = row.dataset.ibanEnd || "";
            const matches = name.includes(query) || ibanEnd.includes(query);
            row.style.display = matches ? "" : "none";
        });

        updateCount();
    });

    listContainer?.addEventListener("click", async (e) => {
        const btn = e.target.closest(".copy-btn");
        if (!btn) return;

        const textToCopy = btn.dataset.copy;
        try {
            await navigator.clipboard.writeText(textToCopy);
            const originalLabel = btn.textContent;
            btn.textContent = "Copié !";
            setTimeout(() => {
                btn.textContent = originalLabel;
            }, 1500);
        } catch {
            btn.textContent = "Erreur";
        }
    });

    // Ouverture / fermeture de la modale
    function toggleModal(show) {
        if (!modal) return;
        modal.hidden = !show;
    }

    openModalBtn?.addEventListener("click", () => toggleModal(true));
    closeModalBtn?.addEventListener("click", () => toggleModal(false));
    cancelModalBtn?.addEventListener("click", () => toggleModal(false));

    modal?.addEventListener("click", (e) => {
        if (e.target === modal) toggleModal(false);
    });

    addForm?.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (formError) {
            formError.hidden = true;
            formError.textContent = "";
        }

        const submitButton = addForm.querySelector('[type="submit"]');
        if (submitButton) submitButton.disabled = true;

        try {
            const formData = new FormData(addForm);
            const response = await fetch(addForm.action, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRF-Token": addForm.dataset.csrfToken,
                },
                body: JSON.stringify(Object.fromEntries(formData.entries())),
            });
            const result = await response.json().catch(() => ({}));

            if (!response.ok) {
                const errors = result.erreurs || ["L'ajout du bénéficiaire a échoué."];
                if (formError) {
                    formError.textContent = errors.join(" ");
                    formError.hidden = false;
                }
                return;
            }

            addForm.reset();
            toggleModal(false);
            window.location.reload();
        } catch {
            if (formError) {
                formError.textContent = "Impossible de joindre le serveur. Réessaie.";
                formError.hidden = false;
            }
        } finally {
            if (submitButton) submitButton.disabled = false;
        }
    });
});
