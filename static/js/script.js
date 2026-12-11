// Script commun à toutes les pages.

// Menu « Plus » de la barre d'onglets mobile (balise <details> dans base.html) :
// il se ferme quand on clique ailleurs ou qu'on appuie sur Échap.
document.addEventListener("click", (e) => {
    const menuOuvert = document.querySelector(".tabbar-plus[open]");
    if (menuOuvert && !menuOuvert.contains(e.target)) {
        menuOuvert.open = false;
    }
});

document.addEventListener("keydown", (e) => {
    const menuOuvert = document.querySelector(".tabbar-plus[open]");
    if (e.key === "Escape" && menuOuvert) {
        menuOuvert.open = false;
        menuOuvert.querySelector("summary").focus();
    }
});
