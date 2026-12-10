"""Crée des clients de démonstration avec des comptes déjà approvisionnés,
et les actualités de démonstration de la banque.

Lancer à la main, depuis la racine du projet :   python seed.py
Rejouable sans risque : un client dont l'e-mail existe déjà est ignoré,
une actualité dont le titre existe déjà aussi.
Tous les clients de démo ont le même mot de passe (voir MOT_DE_PASSE_DEMO).
NE JAMAIS utiliser ces identifiants hors démo.
"""
from app import creer_utilisateur, email_existe, ouvrir_bdd

MOT_DE_PASSE_DEMO = "demo12345"

# Soldes en CENTIMES : 245075 = 2 450,75
CLIENTS_DEMO = [
    {"prenom": "Camille", "nom": "Martin",  "email": "camille.martin@example.com", "phone": "",
    "checking": 245075, "savings": 1200000},
    {"prenom": "Lucas",   "nom": "Bernard", "email": "lucas.bernard@example.com",  "phone": "+33 6 12 34 56 78",
    "checking": 31820,  "savings": 150000},
    {"prenom": "Emma",    "nom": "Dubois",  "email": "emma.dubois@example.com",    "phone": "",
    "checking": 589000, "savings": 1850000},
]

# Actualités de démo. Catégories possibles : voir CATEGORIES_ACTU dans app.py.
# Une ligne vide dans "content" sépare deux paragraphes sur la page de détail.
ACTUALITES_DEMO = [
    {
        "title": "Attention aux faux appels de conseillers",
        "category": "securite",
        "published_at": "2026-12-08",
        "summary": "Des fraudeurs se font passer pour nos conseillers. "
                   "BankUqac ne vous demandera jamais votre mot de passe.",
        "content": "Plusieurs clients nous ont signalé des appels de personnes se présentant comme "
                   "des conseillers BankUqac et demandant leur mot de passe ou un code de validation.\n\n"
                   "Votre conseiller ne vous demandera jamais ces informations, ni par téléphone, "
                   "ni par e-mail, ni par SMS. En cas de doute, raccrochez et prenez rendez-vous "
                   "depuis votre espace client, rubrique Conseiller.",
    },
    {
        "title": "Prenez rendez-vous avec votre conseiller en ligne",
        "category": "banque",
        "published_at": "2026-12-03",
        "summary": "Agence, téléphone ou visio : demandez un rendez-vous en quelques clics "
                   "depuis votre espace client.",
        "content": "Depuis votre espace client, la rubrique Conseiller vous permet de demander "
                   "un rendez-vous en choisissant le motif, le mode (agence, téléphone ou visio), "
                   "la date et le créneau qui vous conviennent.\n\n"
                   "Vous suivez ensuite l'état de vos demandes au même endroit : "
                   "votre conseiller vous recontacte pour confirmer le rendez-vous.",
    },
    {
        "title": "Épargne : faites le point avant la fin de l'année",
        "category": "epargne",
        "published_at": "2026-11-26",
        "summary": "Livret A, versements, objectifs : quelques conseils pour bien préparer "
                   "votre épargne pour l'année prochaine.",
        "content": "La fin de l'année est un bon moment pour vérifier le solde de votre Livret A "
                   "et ajuster vos versements à vos projets.\n\n"
                   "Un virement depuis votre compte courant vers votre Livret A se fait directement "
                   "depuis votre espace client. Pour un projet plus important, votre conseiller "
                   "peut vous présenter les solutions adaptées.",
    },
    {
        "title": "Paiement sans contact : un plafond à votre main",
        "category": "carte",
        "published_at": "2026-11-18",
        "summary": "Découvrez le paiement sans contact plafonné personnalisable "
                   "directement depuis votre espace.",
        "content": "Vous pourrez bientôt choisir vous-même le plafond de vos paiements sans contact, "
                   "dans les limites prévues par votre contrat.\n\n"
                   "Un plafond plus bas limite les risques en cas de perte de votre carte ; "
                   "un plafond plus haut évite de saisir votre code pour les petits achats.",
    },
    {
        "title": "Vos bénéficiaires gérés depuis votre espace",
        "category": "banque",
        "published_at": "2026-11-05",
        "summary": "Ajoutez et retrouvez facilement les personnes à qui vous faites "
                   "régulièrement des virements.",
        "content": "La nouvelle page Bénéficiaires rassemble les comptes vers lesquels vous faites "
                   "des virements. Une recherche par nom ou par fin de numéro de compte vous permet "
                   "de les retrouver rapidement.\n\n"
                   "Pour votre sécurité, un bénéficiaire n'est ajouté que si son nom correspond "
                   "bien au numéro de compte saisi.",
    },
    {
        "title": "Choisir un mot de passe solide",
        "category": "securite",
        "published_at": "2026-10-22",
        "summary": "Longueur, mots inattendus, aucun réemploi : nos conseils pour protéger "
                   "l'accès à votre espace client.",
        "content": "Un bon mot de passe est long : au moins 8 caractères, idéalement une courte "
                   "phrase facile à retenir pour vous mais impossible à deviner.\n\n"
                   "N'utilisez pas le même mot de passe que sur d'autres sites : si l'un d'eux "
                   "est piraté, votre espace BankUqac reste protégé.",
    },
]


def creer_actualites():
    conn, cursor = ouvrir_bdd()
    try:
        for actu in ACTUALITES_DEMO:
            # INSERT OR IGNORE + titre UNIQUE en base : une actualité déjà présente est ignorée.
            cursor.execute(
                "INSERT OR IGNORE INTO news (title, summary, content, category, published_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (actu["title"], actu["summary"], actu["content"], actu["category"], actu["published_at"]),
            )
            etat = "créée" if cursor.rowcount else "déjà présente, ignorée"
            print(f"actualité {etat} : {actu['title']}")
        conn.commit()
    finally:
        conn.close()


def main():
    for client in CLIENTS_DEMO:
        if email_existe(client["email"]):
            print(f"déjà présent, ignoré : {client['email']}")
            continue
        creer_utilisateur(client, MOT_DE_PASSE_DEMO)    # crée le client + courant + Livret A à 0
        conn, cursor = ouvrir_bdd()
        try:
            for type_compte in ("checking", "savings"):
                cursor.execute(
                    "UPDATE accounts SET balance_cents = ? WHERE type = ? AND user_id = "
                    "(SELECT id FROM users WHERE email = ?)",
                    (client[type_compte], type_compte, client["email"]),
                )
            conn.commit()
        finally:
            conn.close()
        print(f"créé : {client['email']}")
    print(f"Mot de passe de démo : {MOT_DE_PASSE_DEMO}")
    creer_actualites()


if __name__ == "__main__":
    main()