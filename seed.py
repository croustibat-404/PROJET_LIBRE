"""Crée des clients de démonstration avec des comptes déjà approvisionnés.

Lancer à la main, depuis la racine du projet :   python seed.py
Rejouable sans risque : un client dont l'e-mail existe déjà est ignoré.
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


if __name__ == "__main__":
    main()