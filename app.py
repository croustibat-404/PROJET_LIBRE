import hmac
import os
import re
import secrets
import sqlite3
from functools import wraps
from pathlib import Path
from datetime import date, timedelta
from decimal import Decimal

from flask import (Flask, abort, flash, jsonify, redirect, render_template,
request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
BDD_PATH = BASE_DIR / "bdd" / "bdd.db"
SCHEMA_PATH = BASE_DIR / "bdd" / "schema.sql"

LONGUEUR_NUMERO_CLIENT = 8     # identifiant de connexion du client
LONGUEUR_NUMERO_COMPTE = 11
LONGUEUR_MIN_MDP = 8
LONGUEUR_MAX_MDP = 128
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TEL_RE = re.compile(r"^\+?[\d\s().-]{6,20}$")

LIBELLES_COMPTES = {"checking": "Compte courant", "savings": "Livret A"}
SYMBOLE_DEVISE = "$"

# Constantes existantes
PLAFOND_PAIEMENT_DEFAUT_CENTS = 250_000      # 2 500,00 par défaut
PLAFOND_PAIEMENT_MAX_CENTS = 1_000_000       # 10 000,00 maximum autorisé
PLAFOND_RETRAIT_DEFAUT_CENTS = 50_000        # 500,00 par défaut
PLAFOND_RETRAIT_MAX_CENTS = 200_000          # 2 000,00 maximum autorisé

# Ajoute les minimums (en centimes) :
PLAFOND_PAIEMENT_MIN_CENTS = 10_000          # 100,00 $ minimum
PLAFOND_RETRAIT_MIN_CENTS = 5_000            # 50,00 $ minimum


# Rendez-vous conseiller : clé stockée en base -> libellé affiché.
# Les clés doivent correspondre aux CHECK de la table appointments (bdd/schema.sql).
MOTIFS_RDV = {
    "compte": "Gestion du compte",
    "epargne": "Épargne et placements",
    "credit": "Crédit / prêt",
    "carte": "Carte bancaire",
    "autre": "Autre demande",
}
CANAUX_RDV = {"agence": "En agence", "telephone": "Par téléphone", "visio": "En visio"}
CRENEAUX_RDV = {
    "matin": "Matin (9h - 12h)",
    "midi": "Midi (12h - 14h)",
    "apres-midi": "Après-midi (14h - 17h)",
}
STATUTS_RDV = {"pending": "En attente", "confirmed": "Confirmé", "cancelled": "Annulé"}
LONGUEUR_MAX_MESSAGE_RDV = 1000
DELAI_MAX_RDV_JOURS = 90       # on ne peut pas demander un rendez-vous plus de 3 mois à l'avance

# Actualités : catégorie stockée en base
# Les clés doivent correspondre au CHECK de la table news (bdd/schema.sql).
CATEGORIES_ACTU = {
    "carte": "Carte bancaire",
    "epargne": "Épargne et marchés",
    "securite": "Sécurité",
    "banque": "Vie de la banque",
}
# Icône de chaque catégorie : nom d'une icône dessinée dans templates/_icones.html
ICONES_ACTU = {"carte": "carte", "epargne": "epargne", "securite": "bouclier", "banque": "banque"}
NB_ACTUALITES_ACCUEIL = 3      # nombre d'actualités affichées sur la page d'accueil

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-only-change-me")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

def ouvrir_bdd():
    conn = sqlite3.connect(BDD_PATH)
    conn.row_factory = sqlite3.Row    # accès aux colonnes par leur nom : ligne["balance_cents"]
    cursor = conn.cursor()
    cursor.execute("PRAGMA foreign_keys = ON;")
    return conn, cursor

@app.context_processor
def profil_utilisateur_connecte():
    """Renvoie le nom de l'utilisateur connecté"""
    user_id = session.get("user_id")
    if user_id is None:
        return {}

    conn, cursor = ouvrir_bdd()
    try:
        cursor.execute(
            "SELECT first_name, last_name FROM users WHERE id = ?",
            (user_id,),
        )
        utilisateur = cursor.fetchone()
    finally:
        conn.close()

    if utilisateur is None:
        return {"user_name": "Client", "user_initials": "?"}

    prenom = utilisateur["first_name"].strip()
    nom = utilisateur["last_name"].strip()
    initiales = f"{prenom[:1]}{nom[:1]}".upper() or "?"
    nom_affiche = f"{prenom} {nom[:1].upper()}".strip() or "Client"
    return {"user_name": nom_affiche, "user_initials": initiales}

def crea_table_bdd():
    conn, cursor = ouvrir_bdd()
    try:
        with open(SCHEMA_PATH, "r", encoding="utf-8") as fichier:
            cursor.executescript(fichier.read())
        conn.commit()
    finally:
        conn.close()

crea_table_bdd()

def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]

app.jinja_env.globals["csrf_token"] = csrf_token

@app.before_request
def verifier_csrf():
    if request.method == "POST":
        # Les formulaires classiques transmettent le jeton dans le corps ;
        # le formulaire de bénéficiaire en JSON l'envoie dans cet en-tête.
        recu = (
            request.headers.get("X-CSRF-Token", "")
            if request.is_json
            else request.form.get("csrf_token", "")
        )
        attendu = session.get("csrf", "")
        if not attendu or not hmac.compare_digest(recu, attendu):
            abort(400)

def generer_numero_unique(cursor, table, colonne, longueur):
    """Tire un numéro aléatoire (avec des zéros devant si besoin) jusqu'à en trouver un libre.
    `table` et `colonne` viennent du code, jamais de l'utilisateur (sinon : injection SQL)."""
    while True:
        numero = f"{secrets.randbelow(10 ** longueur):0{longueur}d}"
        cursor.execute(f"SELECT 1 FROM {table} WHERE {colonne} = ?", (numero,))
        if cursor.fetchone() is None:
            return numero

def email_existe(email):
    conn, cursor = ouvrir_bdd()
    try:
        cursor.execute("SELECT 1 FROM users WHERE email = ?", (email,))
        return cursor.fetchone() is not None
    finally:
        conn.close()

def valider_inscription(donnees, mot_de_passe, confirmation):
    """Retourne la liste des messages d'erreur (liste vide = tout est valide).
    Le navigateur valide aussi (required, type=email...) mais on ne s'y fie JAMAIS :
    n'importe qui peut envoyer une requête POST sans passer par notre formulaire."""
    erreurs = []
    for cle, libelle in (("prenom", "Le prénom"), ("nom", "Le nom")):
        if not donnees[cle]:
            erreurs.append(f"{libelle} est obligatoire.")
        elif len(donnees[cle]) > 100:
            erreurs.append(f"{libelle} est trop long (100 caractères max).")

    if not EMAIL_RE.match(donnees["email"]) or len(donnees["email"]) > 254:
        erreurs.append("L'adresse e-mail n'est pas valide.")

    if donnees["phone"] and not TEL_RE.match(donnees["phone"]):
        erreurs.append("Le numéro de téléphone n'est pas valide.")

    if not LONGUEUR_MIN_MDP <= len(mot_de_passe) <= LONGUEUR_MAX_MDP:
        erreurs.append(f"Le mot de passe doit contenir entre {LONGUEUR_MIN_MDP} "
                    f"et {LONGUEUR_MAX_MDP} caractères.")
    elif mot_de_passe != confirmation:
        erreurs.append("Les deux mots de passe ne correspondent pas.")
    return erreurs

def creer_utilisateur(donnees, mot_de_passe):
    """Crée le client ET ses deux comptes (courant + Livret A) dans UNE transaction :
    soit tout existe, soit rien. Retourne le numéro client (identifiant de connexion)."""
    conn, cursor = ouvrir_bdd()
    try:
        numero_client = generer_numero_unique(cursor, "users", "client_number", LONGUEUR_NUMERO_CLIENT)
        cursor.execute(
            "INSERT INTO users (client_number, first_name, last_name, email, phone, password_hash) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (numero_client, donnees["prenom"], donnees["nom"], donnees["email"],
            donnees["phone"] or None,                      # vide -> NULL en base
            generate_password_hash(mot_de_passe)),         # on stocke l'empreinte, jamais le mot de passe
        )
        user_id = cursor.lastrowid
        for type_compte in ("checking", "savings"):
            numero_compte = generer_numero_unique(cursor, "accounts", "account_number", LONGUEUR_NUMERO_COMPTE)
            cursor.execute(
                "INSERT INTO accounts (user_id, type, account_number, balance_cents) VALUES (?, ?, ?, 1000)",
                (user_id, type_compte, numero_compte),
            )
        conn.commit()
        return numero_client
    finally:
        conn.close()
        
class VirementRefuse(Exception):
    """Refus métier : le message peut être montré à l'utilisateur."""


MOTIF_MAX = 140


def effectuer_virement(user_id, compte_source_id, compte_dest_id, montant_cents, motif=""):
    """Débite le compte source, crédite le destinataire, enregistre dans `transfers`.
    Retourne l'id du virement. Lève VirementRefuse pour tout refus métier."""

    if not isinstance(montant_cents, int) or montant_cents <= 0:
        raise VirementRefuse("Le montant doit être un entier positif.")
    if compte_source_id == compte_dest_id:
        raise VirementRefuse("Le compte source et le compte destinataire doivent être différents.")
    motif = motif.strip()
    if len(motif) > MOTIF_MAX:
        raise VirementRefuse(f"Le motif ne peut pas dépasser {MOTIF_MAX} caractères.")

    conn, cursor = ouvrir_bdd()
    try:
        cursor.execute("BEGIN IMMEDIATE")   # verrou : personne d'autre n'écrit pendant le virement

        compte = cursor.execute("SELECT id, type, balance_cents FROM accounts WHERE id = ? AND user_id = ?", (compte_source_id, user_id))

        compte = cursor.fetchone()
        if compte is None:
            raise VirementRefuse("Compte source introuvable ou non autorisé.")
        destinataire_aut = cursor.execute("SELECT id FROM accounts WHERE id = ? AND (user_id = ? OR id IN (SELECT target_account_id FROM beneficiaries WHERE user_id = ?))", (compte_dest_id, user_id, user_id))
        destinataire = destinataire_aut.fetchone()
        if destinataire is None:
            raise VirementRefuse("Compte destinataire introuvable ou non autorisé.")
        type_source = compte["type"]
        if type_source == "savings":
            cursor.execute("SELECT user_id FROM accounts WHERE id = ?", (compte_dest_id,))
            destinataire_user_id = cursor.fetchone()["user_id"]
            if destinataire_user_id != user_id:
                raise VirementRefuse("Les virements depuis un Livret A ne peuvent se faire que vers vos propres comptes.")
        cursor.execute("UPDATE accounts SET balance_cents = balance_cents - ? WHERE id = ? AND balance_cents >= ?", (montant_cents, compte_source_id, montant_cents))
        if cursor.rowcount != 1:
            raise VirementRefuse("Solde insuffisant.")
        cursor.execute("UPDATE accounts SET balance_cents = balance_cents + ? WHERE id = ?", (montant_cents, compte_dest_id))
        if cursor.rowcount != 1:
            raise VirementRefuse("Erreur lors du crédit du compte destinataire.")
        transfer_data = (compte_source_id, compte_dest_id, montant_cents, motif or None, 'completed')
        cursor.execute("INSERT INTO transfers (from_account_id, to_account_id, amount_cents, label, status) VALUES (?, ?, ?, ?, ?)", transfer_data)
        virement_id = cursor.lastrowid

        conn.commit()       # UN SEUL commit, tout à la fin
        return virement_id
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
# Hash factice : on fait le même calcul même si l'e-mail n'existe pas, pour que le temps
# de réponse ne révèle pas quelles adresses sont inscrites.
DUMMY_HASH = generate_password_hash("dummy")

def verifier_identifiants(email, mot_de_passe):
    """Retourne l'id du client si l'e-mail et le mot de passe sont bons, sinon None."""
    conn, cursor = ouvrir_bdd()
    try:
        cursor.execute("SELECT id, password_hash FROM users WHERE email = ?", (email,))
        ligne = cursor.fetchone()
    finally:
        conn.close()
    mot_de_passe_ok = check_password_hash(ligne[1] if ligne else DUMMY_HASH, mot_de_passe)
    if ligne and mot_de_passe_ok:
        return ligne[0]
    return None

def login_required(vue):
    """Décorateur : réserve une route aux utilisateurs connectés.
    À placer SOUS @app.route(...). Sinon : redirection vers /connexion."""
    @wraps(vue)                      # conserve le nom de la fonction (Flask en a besoin)
    def vue_protegee(*args, **kwargs):
        if "user_id" not in session:
            flash("Veuillez vous connecter pour accéder à cette page.", "error")
            return redirect(url_for("login"))
        return vue(*args, **kwargs)
    return vue_protegee


def comptes_du_client(user_id):
    conn, cursor = ouvrir_bdd()
    try:
        cursor.execute(
            "SELECT id, type, account_number, balance_cents FROM accounts "
            "WHERE user_id = ? ORDER BY id",
            (user_id,),
        )
        return cursor.fetchall()
    finally:
        conn.close()

def derniers_mouvements(user_id, limite=5):
    conn, cursor = ouvrir_bdd()
    try:
        cursor.execute(
            "SELECT t.amount_cents, t.label, "
            "       strftime('%d/%m/%Y', t.created_at, 'localtime') AS date_txt, "
            "       fa.type AS from_type, ta.type AS to_type, "
            "       fa.user_id AS from_user_id, ta.user_id AS to_user_id, "
            "       fu.first_name AS from_prenom, fu.last_name AS from_nom, "
            "       tu.first_name AS to_prenom, tu.last_name AS to_nom "
            "FROM transfers t "
            "JOIN accounts fa ON fa.id = t.from_account_id "
            "JOIN accounts ta ON ta.id = t.to_account_id "
            "JOIN users fu ON fu.id = fa.user_id "
            "JOIN users tu ON tu.id = ta.user_id "
            "WHERE fa.user_id = ? OR ta.user_id = ? "
            "ORDER BY t.created_at DESC, t.id DESC "
            "LIMIT ?",
            (user_id, user_id, limite),
        )
        lignes = cursor.fetchall()
    finally:
        conn.close()

    mouvements = []
    for l in lignes:
        if l["from_user_id"] == user_id and l["to_user_id"] == user_id:      # entre mes comptes
            nom = "Entre vos comptes"
            detail = f"{libelle_compte(l['from_type'])} → {libelle_compte(l['to_type'])}"
            signe, classe = "", "neutral"
        elif l["from_user_id"] == user_id:                                    # j'envoie
            nom = f"{l['to_prenom']} {l['to_nom']}"
            detail = l["label"] or "Virement"
            signe, classe = "-", "negative"
        else:                                                                 # je reçois
            nom = f"{l['from_prenom']} {l['from_nom']}"
            detail = l["label"] or "Virement"
            signe, classe = "+", "positive"
        mouvements.append({"nom": nom, "detail": detail, "date": l["date_txt"],
                            "montant_cents": l["amount_cents"], "signe": signe, "classe": classe})
    return mouvements

@app.template_filter("montant")
def formater_montant(centimes):
    """125050 -> '1 250,50 $'  (la base stocke des centimes entiers)."""
    signe = "-" if centimes < 0 else ""
    entier, reste = divmod(abs(centimes), 100)
    entier_txt = f"{entier:,}".replace(",", "\u202f")
    return f"{signe}{entier_txt},{reste:02d}\u00a0{SYMBOLE_DEVISE}"


@app.template_filter("libelle_compte")
def libelle_compte(type_compte):
    return LIBELLES_COMPTES.get(type_compte, type_compte)

@app.context_processor
def infos_utilisateur():
    """Rend `user_name` ('Camille M'), `user_prenom` ('Camille') et `user_initiales` ('CM')
    disponibles dans TOUS les templates."""
    user_id = session.get("user_id")
    if user_id is None:
        return {}
    conn, cursor = ouvrir_bdd()
    try:
        cursor.execute("SELECT first_name, last_name FROM users WHERE id = ?", (user_id,))
        ligne = cursor.fetchone()
    finally:
        conn.close()
    if ligne is None:          # cookie resté après une régénération de la base
        return {}
    prenom, nom = ligne["first_name"].strip(), ligne["last_name"].strip()
    return {
        "user_name": f"{prenom} {nom[:1].upper()}",
        "user_prenom": prenom,
        "user_initiales": (prenom[:1] + nom[:1]).upper(),
    }

@app.template_filter("libelle_motif")
def libelle_motif(motif):
    return MOTIFS_RDV.get(motif, motif)


@app.template_filter("libelle_canal")
def libelle_canal(canal):
    return CANAUX_RDV.get(canal, canal)


@app.template_filter("libelle_creneau")
def libelle_creneau(creneau):
    return CRENEAUX_RDV.get(creneau, creneau)


@app.template_filter("libelle_statut")
def libelle_statut(statut):
    return STATUTS_RDV.get(statut, statut)


@app.template_filter("date_fr")
def date_fr(date_iso):
    """'2026-12-15' -> '15/12/2026'  (même format que la date affichée sur l'accueil)."""
    try:
        return date.fromisoformat(date_iso).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return date_iso


@app.template_filter("categorie_actu")
def categorie_actu(categorie):
    return CATEGORIES_ACTU.get(categorie, categorie)


@app.template_filter("icone_actu")
def icone_actu(categorie):
    return ICONES_ACTU.get(categorie, "actualites")


def nettoyer_numero_compte(numero_brut):
    return re.sub(r"\s+", "", (numero_brut or ""))


def normaliser_nom(nom):
    return " ".join((nom or "").split()).casefold()


def valider_beneficiaire(prenom, nom, numero_compte, banque):
    erreurs = []
    if not prenom or len(prenom) > 100:
        erreurs.append("Le prénom du bénéficiaire est obligatoire (100 caractères max).")
    if not nom or len(nom) > 100:
        erreurs.append("Le nom du bénéficiaire est obligatoire (100 caractères max).")
    if not re.fullmatch(r"\d{11}", numero_compte):
        erreurs.append("Le numéro de compte doit contenir exactement 11 chiffres.")
    if banque and len(banque) > 120:
        erreurs.append("Le nom de la banque est trop long (120 caractères max).")
    return erreurs


def trouver_compte_beneficiaire(prenom, nom, numero_compte, user_id=None):
    conn, cursor = ouvrir_bdd()
    try:
        cursor.execute(
            "SELECT accounts.id AS account_id, accounts.user_id AS owner_id, "
            "users.first_name, users.last_name, accounts.account_number "
            "FROM accounts JOIN users ON users.id = accounts.user_id "
            "WHERE accounts.account_number = ?",
            (numero_compte,),
        )
        compte = cursor.fetchone()
        if compte is None:
            return None
        if normaliser_nom(compte["first_name"]) != normaliser_nom(prenom):
            return None
        if normaliser_nom(compte["last_name"]) != normaliser_nom(nom):
            return None
        if user_id is not None and compte["owner_id"] == user_id:
            return None
        return dict(compte)
    finally:
        conn.close()


def recuperer_beneficiaires(user_id=None):
    conn, cursor = ouvrir_bdd()
    try:
        if user_id is not None:
            cursor.execute(
                "SELECT id, first_name AS prenom, last_name AS nom, iban, bank_name AS banque "
                "FROM beneficiaries WHERE user_id = ? ORDER BY created_at DESC, id DESC",
                (user_id,),
            )
        else:
            cursor.execute(
                "SELECT id, first_name AS prenom, last_name AS nom, iban, bank_name AS banque "
                "FROM beneficiaries ORDER BY created_at DESC, id DESC"
            )
        return [dict(row) for row in cursor.fetchall()]
    finally:
        conn.close()


def ajouter_beneficiaire(prenom, nom, numero_compte, target_account_id, banque=None, user_id=None):
    conn, cursor = ouvrir_bdd()
    try:
        cursor.execute(
            "INSERT INTO beneficiaries "
            "(user_id, target_account_id, first_name, last_name, iban, bank_name) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, target_account_id, prenom, nom, numero_compte, banque or None),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def valider_rendez_vous(motif, canal, date_txt, creneau, message):
    """Retourne la liste des messages d'erreur (liste vide = tout est valide).
    Comme pour l'inscription, les <select> et le champ date du navigateur ne suffisent pas :
    on revérifie tout côté serveur."""
    erreurs = []
    if motif not in MOTIFS_RDV:
        erreurs.append("Veuillez choisir un motif de rendez-vous.")
    if canal not in CANAUX_RDV:
        erreurs.append("Veuillez choisir un mode de rendez-vous.")
    if creneau not in CRENEAUX_RDV:
        erreurs.append("Veuillez choisir un créneau.")

    date_souhaitee = None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_txt):
        try:
            date_souhaitee = date.fromisoformat(date_txt)
        except ValueError:            # ex. 2026-02-31
            pass
    if date_souhaitee is None:
        erreurs.append("La date souhaitée n'est pas valide.")
    else:
        aujourd_hui = date.today()
        if date_souhaitee <= aujourd_hui:
            erreurs.append("La date souhaitée doit être au plus tôt demain.")
        elif date_souhaitee > aujourd_hui + timedelta(days=DELAI_MAX_RDV_JOURS):
            erreurs.append(f"La date souhaitée doit être dans les {DELAI_MAX_RDV_JOURS} prochains jours.")
        elif date_souhaitee.weekday() >= 5:      # 5 = samedi, 6 = dimanche
            erreurs.append("Les conseillers ne reçoivent pas le week-end.")

    if len(message) > LONGUEUR_MAX_MESSAGE_RDV:
        erreurs.append(f"Le message est trop long ({LONGUEUR_MAX_MESSAGE_RDV} caractères max).")
    return erreurs


def ajouter_rendez_vous(user_id, motif, canal, date_txt, creneau, message):
    """Enregistre une demande de rendez-vous (statut 'pending' par défaut en base)."""
    conn, cursor = ouvrir_bdd()
    try:
        cursor.execute(
            "INSERT INTO appointments "
            "(user_id, subject, channel, preferred_date, time_slot, message) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, motif, canal, date_txt, creneau, message or None),   # vide -> NULL en base
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def rendez_vous_du_client(user_id):
    """Demandes du client, la plus récente en premier."""
    conn, cursor = ouvrir_bdd()
    try:
        cursor.execute(
            "SELECT id, subject, channel, preferred_date, time_slot, message, status "
            "FROM appointments WHERE user_id = ? ORDER BY created_at DESC, id DESC",
            (user_id,),
        )
        return cursor.fetchall()
    finally:
        conn.close()

def recuperer_profil(user_id):
    conn, cursor = ouvrir_bdd()
    try:
        cursor.execute(
            "SELECT first_name, last_name, email, phone, client_number, created_at FROM users WHERE id = ?", (user_id,),
        )
        profil = cursor.fetchone()
        if profil is None:
            return None
        return {
            "first_name": profil["first_name"],
            "last_name": profil["last_name"],
            "email": profil["email"],
            "phone": profil["phone"] or "",
            "client_number": profil["client_number"],
            "created_at": profil["created_at"],
        }
    except sqlite3.Error:
        return None
    finally:
        conn.close()

def changer_mdp(user_id, ancien_mdp, nouveau_mdp, confirmation):
    conn, cursor = ouvrir_bdd()
    try:
        cursor.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,),)
        ligne = cursor.fetchone()
        if ligne is None:
            return ["Utilisateur introuvable."]
        if not check_password_hash(ligne["password_hash"], ancien_mdp):
            return ["L'ancien mot de passe est incorrect."]
        if nouveau_mdp != confirmation:
            return ["Le nouveau mot de passe et sa confirmation ne correspondent pas."]
        if not LONGUEUR_MIN_MDP <= len(nouveau_mdp) <= LONGUEUR_MAX_MDP:
            return [f"Le mot de passe doit contenir entre {LONGUEUR_MIN_MDP} "
                    f"et {LONGUEUR_MAX_MDP} caractères."]
        nouveau_hash = generate_password_hash(nouveau_mdp)
        cursor.execute("UPDATE users SET password_hash = ? WHERE id = ?", (nouveau_hash, user_id))
        conn.commit()
        return []
    except sqlite3.Error:
        return ["Une erreur est survenue lors de la mise à jour du mot de passe."]
    finally:
        conn.close()

def recuperer_actualites(limite=None):
    """Actualités déjà publiées, la plus récente en premier.
    Une actualité datée dans le futur reste cachée jusqu'à sa date de publication."""
    conn, cursor = ouvrir_bdd()
    try:
        requete = ("SELECT id, title, summary, category, published_at FROM news "
                   "WHERE published_at <= ? ORDER BY published_at DESC, id DESC")
        parametres = [date.today().isoformat()]
        if limite is not None:
            requete += " LIMIT ?"
            parametres.append(limite)
        cursor.execute(requete, parametres)
        return cursor.fetchall()
    finally:
        conn.close()


def actualite_par_id(actualite_id):
    """Une actualité publiée, ou None si elle n'existe pas (ou pas encore)."""
    conn, cursor = ouvrir_bdd()
    try:
        cursor.execute(
            "SELECT id, title, summary, content, category, published_at FROM news "
            "WHERE id = ? AND published_at <= ?",
            (actualite_id, date.today().isoformat()),
        )
        return cursor.fetchone()
    finally:
        conn.close()


# ---------------------------------------------------------------- Plafonds et carte
PLAFOND_PAIEMENT_DEFAUT_CENTS = 250_000      # 2 500,00 par défaut
PLAFOND_PAIEMENT_MAX_CENTS = 1_000_000       # 10 000,00 maximum autorisé par la banque
PLAFOND_RETRAIT_DEFAUT_CENTS = 50_000        # 500,00 par défaut
PLAFOND_RETRAIT_MAX_CENTS = 200_000          # 2 000,00 maximum autorisé par la banque
PLAFOND_LIVRET_A_CENTS = 2_295_000           # 22 950,00 : plafond de dépôt du Livret A


class PlafondInvalide(Exception):
    """Refus métier sur les plafonds : le message peut être montré à l'utilisateur."""


def centimes_en_saisie(centimes):
    return f"{centimes // 100},{centimes % 100:02d}"


@app.template_filter("saisie")
def saisie_montant(centimes):
    return centimes_en_saisie(centimes)


def plafonds_du_compte(compte_id):
    conn, cursor = ouvrir_bdd()
    try:
        cursor.execute("SELECT payment_limit_cents, withdrawal_limit_cents FROM account_limits "
                       "WHERE account_id = ?", (compte_id,))
        ligne = cursor.fetchone()
    finally:
        conn.close()
    if ligne is None:
        return {"payment_limit_cents": PLAFOND_PAIEMENT_DEFAUT_CENTS,
                "withdrawal_limit_cents": PLAFOND_RETRAIT_DEFAUT_CENTS}
    return {"payment_limit_cents": ligne["payment_limit_cents"],
            "withdrawal_limit_cents": ligne["withdrawal_limit_cents"]}


def comptes_avec_plafonds(user_id):
    resultat = []
    for ligne in comptes_du_client(user_id):
        compte = dict(ligne)
        if compte["type"] == "checking":
            compte.update(plafonds_du_compte(compte["id"]))
            compte["payment_limit_min_cents"] = PLAFOND_PAIEMENT_MIN_CENTS
            compte["payment_limit_max_cents"] = PLAFOND_PAIEMENT_MAX_CENTS
            compte["withdrawal_limit_min_cents"] = PLAFOND_RETRAIT_MIN_CENTS
            compte["withdrawal_limit_max_cents"] = PLAFOND_RETRAIT_MAX_CENTS

        else:
            compte["plafond_depot_cents"] = PLAFOND_LIVRET_A_CENTS
            compte["taux_remplissage"] = min(100, compte["balance_cents"] * 100 // PLAFOND_LIVRET_A_CENTS)
        resultat.append(compte)
    return resultat


def modifier_plafonds(user_id, compte_id, paiement_cents, retrait_cents):
    if type(compte_id) is not int or not 0 < compte_id < 2**63:
        raise PlafondInvalide("Compte introuvable.")
    for valeur in (paiement_cents, retrait_cents):
        if type(valeur) is not int or valeur <= 0:
            raise PlafondInvalide("Les plafonds doivent être des montants supérieurs à 0.")
            
    # Ajoute la vérification du minimum ici :
    if paiement_cents < PLAFOND_PAIEMENT_MIN_CENTS:
        raise PlafondInvalide(f"Le plafond de paiement doit être d'au moins {formater_montant(PLAFOND_PAIEMENT_MIN_CENTS)}.")
    if retrait_cents < PLAFOND_RETRAIT_MIN_CENTS:
        raise PlafondInvalide(f"Le plafond de retrait doit être d'au moins {formater_montant(PLAFOND_RETRAIT_MIN_CENTS)}.")

    if paiement_cents > PLAFOND_PAIEMENT_MAX_CENTS:
        raise PlafondInvalide(f"Le plafond de paiement ne peut pas dépasser {formater_montant(PLAFOND_PAIEMENT_MAX_CENTS)}.")
    if retrait_cents > PLAFOND_RETRAIT_MAX_CENTS:
        raise PlafondInvalide(f"Le plafond de retrait ne peut pas dépasser {formater_montant(PLAFOND_RETRAIT_MAX_CENTS)}.")



def page_comptes(statut=200):
    user_id = session["user_id"]
    profil = recuperer_profil(user_id)
    titulaire = f"{profil['first_name']} {profil['last_name']}" if profil else ""
    return render_template("comptes.html", comptes=comptes_avec_plafonds(user_id),
                           titulaire=titulaire, form=request.form), statut


@app.route("/")
@login_required
def accueil():
    comptes = comptes_du_client(session["user_id"])
    compte_courant = next((c for c in comptes if c["type"] == "checking"), None)
    return render_template(
        "index.html",
        actualites=recuperer_actualites(limite=NB_ACTUALITES_ACCUEIL),
        solde_courant=compte_courant["balance_cents"] if compte_courant else 0,
        autres_comptes=[c for c in comptes if c["type"] != "checking"],
        date_du_jour=date.today().strftime("%d/%m/%Y"),
        mouvements=derniers_mouvements(session["user_id"]),
        plafond_paiement=(plafonds_du_compte(compte_courant["id"])["payment_limit_cents"]
                          if compte_courant else PLAFOND_PAIEMENT_DEFAUT_CENTS),
    )


@app.route("/connexion", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("connexion.html")
    email = request.form.get("email", "").strip().lower()
    mot_de_passe = request.form.get("password", "")
    user_id = verifier_identifiants(email, mot_de_passe)
    if user_id is None:
        flash("Identifiant ou mot de passe incorrect.", "error")
        return render_template("connexion.html"), 401
    session.clear()
    session["user_id"] = user_id
    flash("Connexion réussie !")
    return redirect(url_for("accueil"))


@app.route("/deconnexion", methods=["POST"])
def logout():
    # POST uniquement (+ jeton CSRF vérifié par verifier_csrf) : un simple lien ou une image
    # sur un autre site ne doit pas pouvoir déconnecter l'utilisateur.
    session.clear()
    flash("Vous êtes déconnecté.")
    return redirect(url_for("login"))


@app.route("/comptes")
@login_required
def comptes():
    # L'identifiant vient TOUJOURS de la session, jamais de l'URL ni d'un formulaire :
    # sinon un client pourrait lire les comptes d'un autre en changeant un numéro (faille IDOR).
    return page_comptes()


@app.route("/comptes/<int:compte_id>/plafonds", methods=["POST"])
@login_required
def plafonds(compte_id):
    try:
        paiement = montant_en_centimes(request.form.get("plafond_paiement", ""))
        retrait = montant_en_centimes(request.form.get("plafond_retrait", ""))
        modifier_plafonds(session["user_id"], compte_id, paiement, retrait)
    except (VirementRefuse, PlafondInvalide) as erreur:
        flash(str(erreur), "error")
        return page_comptes(400)
    flash("Plafonds mis à jour.", "success")
    return redirect(url_for("comptes"))


@app.route("/conseiller", methods=["GET", "POST"])
@login_required
def conseiller():
    form, erreurs = {}, []
    if request.method == "POST":
        form = {cle: request.form.get(cle, "").strip()
                for cle in ("motif", "canal", "date", "creneau", "message")}
        erreurs = valider_rendez_vous(form["motif"], form["canal"], form["date"],
                                      form["creneau"], form["message"])
        if not erreurs:
            # user_id pris dans la session : un client ne peut pas créer de demande au nom d'un autre.
            ajouter_rendez_vous(session["user_id"], form["motif"], form["canal"], form["date"],
                                form["creneau"], form["message"])
            flash("Votre demande de rendez-vous a bien été envoyée. "
                  "Un conseiller vous recontactera pour la confirmer.", "success")
            # Redirection après le POST : actualiser la page ne renvoie pas la demande une 2e fois.
            return redirect(url_for("conseiller"))

    aujourd_hui = date.today()
    return render_template(
        "conseiller.html",
        active_page="conseiller",
        erreurs=erreurs,
        form=form,
        motifs=MOTIFS_RDV,
        canaux=CANAUX_RDV,
        creneaux=CRENEAUX_RDV,
        date_min=(aujourd_hui + timedelta(days=1)).isoformat(),
        date_max=(aujourd_hui + timedelta(days=DELAI_MAX_RDV_JOURS)).isoformat(),
        delai_max=DELAI_MAX_RDV_JOURS,
        longueur_max_message=LONGUEUR_MAX_MESSAGE_RDV,
        rendez_vous=rendez_vous_du_client(session["user_id"]),
    ), 400 if erreurs else 200


@app.route("/actualites")
def actualites():
    # Page publique : pas de @login_required, les actualités sont visibles sans être connecté.
    return render_template(
        "actualites.html",
        active_page="actualites",
        actualites=recuperer_actualites(),
    )


@app.route("/actualites/<int:actualite_id>")
def actualite(actualite_id):
    # <int:...> : Flask refuse déjà tout ce qui n'est pas un nombre (404).
    article = actualite_par_id(actualite_id)
    if article is None:
        abort(404)               # inexistante ou pas encore publiée
    return render_template("actualite.html", active_page="actualites", actualite=article)


@app.route("/inscription", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("inscription.html", erreurs=[], form={})

    donnees = {cle: request.form.get(cle, "").strip()
            for cle in ("nom", "prenom", "email", "phone")}
    donnees["email"] = donnees["email"].lower()
    mot_de_passe = request.form.get("password", "")
    confirmation = request.form.get("password_confirm", "")

    erreurs = valider_inscription(donnees, mot_de_passe, confirmation)
    if not erreurs and email_existe(donnees["email"]):
        erreurs.append("Un compte existe déjà avec cette adresse e-mail.")

    if not erreurs:
        try:
            numero_client = creer_utilisateur(donnees, mot_de_passe)
        except sqlite3.IntegrityError:
            erreurs.append("Un compte existe déjà avec cette adresse e-mail.")

    if erreurs:
        return render_template("inscription.html", erreurs=erreurs, form=donnees), 400

    flash(f"Compte créé ! Votre adresse e-mail est {numero_client}. "
        "Notez-la : elle vous servira à vous connecter.")
    return redirect(url_for("login"))


@app.route("/beneficiaires", methods=["GET", "POST"])
@login_required
def beneficiaires():
    user_id = session.get("user_id")

    if request.method == "POST":
        est_json = request.is_json
        donnees_json = request.get_json(silent=True) if est_json else None
        source = donnees_json if isinstance(donnees_json, dict) else request.form

        prenom = str(source.get("prenom", "")).strip()
        nom = str(source.get("nom", "")).strip()
        numero_compte = nettoyer_numero_compte(str(source.get("iban", "")))
        banque = str(source.get("banque", "")).strip()

        erreurs = valider_beneficiaire(prenom, nom, numero_compte, banque)
        compte = None
        if not erreurs:
            compte = trouver_compte_beneficiaire(
                prenom, nom, numero_compte, user_id=user_id
            )
            if compte is None:
                erreurs.append(
                    "Les informations ne correspondent à aucun compte admissible."
                )
        if erreurs:
            if est_json:
                return jsonify({"ok": False, "erreurs": erreurs}), 400
            for err in erreurs:
                flash(err, "error")
            return redirect(url_for("beneficiaires"))

        try:
            nouvel_id = ajouter_beneficiaire(
                prenom,
                nom,
                numero_compte,
                compte["account_id"],
                banque,
                user_id=user_id,
            )
        except sqlite3.IntegrityError:
            erreurs = ["Ce compte est déjà enregistré comme bénéficiaire."]
            if est_json:
                return jsonify({"ok": False, "erreurs": erreurs}), 409
            flash(erreurs[0], "error")
            return redirect(url_for("beneficiaires"))

        if est_json:
            return (
                jsonify(
                    {
                        "ok": True,
                        "beneficiaire": {
                            "id": nouvel_id,
                            "prenom": prenom,
                            "nom": nom,
                            "iban": numero_compte,
                            "banque": banque or "Banque partenaire",
                            "target_account_id": compte["account_id"],
                        },
                    }
                ),
                201,
            )

        flash("Bénéficiaire ajouté avec succès.", "success")
        return redirect(url_for("beneficiaires"))

    liste = recuperer_beneficiaires(user_id=user_id)
    return render_template(
        "beneficiaires.html",
        active_page="beneficiaires",
        beneficiaires=liste,
    )

MONTANT_RE = re.compile(r"[0-9]{1,9}([.,][0-9]{1,2})?")
ID_RE = re.compile(r"[0-9]{1,18}")

@app.route("/profil", methods=["GET"])
@login_required
def profil():
    user_id = session.get("user_id")
    donnes_profil = recuperer_profil(user_id)
    if donnes_profil is None:
        flash("Profil introuvable.", "error")
        return redirect(url_for("comptes"))
    return render_template(
        "espace_client.html",
        active_page="espace",
        profil=donnes_profil,
    )

@app.route("/modifier_mdp", methods=["GET", "POST"])
@login_required
def modifier_mot_de_passe():
    user_id = session.get("user_id")

    if request.method == "GET":
        return render_template(
            "modifier_mot_de_passe.html",
            active_page="espace",
            erreurs=[],
            form={}
        )

    # Récupération des champs du formulaire
    ancien_mdp = request.form.get("ancien_mdp", "")
    nouveau_mdp = request.form.get("nouveau_mdp", "")
    confirmation = request.form.get("confirmation", "")

    # Vérification et modification du mot de passe
    erreurs = changer_mdp(
        user_id,
        ancien_mdp,
        nouveau_mdp,
        confirmation
    )

    # Si des erreurs sont rencontrées
    if erreurs:
        return render_template(
            "modifier_mot_de_passe.html",
            active_page="espace",
            erreurs=erreurs,
            form={}
        ), 400

    # Si tout s'est bien passé
    flash("Votre mot de passe a été modifié avec succès.", "success")
    return redirect(url_for("profil"))



def montant_en_centimes(saisie):
    """'12,50' -> 1250. Lève VirementRefuse si la saisie n'est pas un montant valide."""
    if not isinstance(saisie, str):
        raise VirementRefuse("Montant invalide.")
    saisie = saisie.strip()
    if not MONTANT_RE.fullmatch(saisie):
        raise VirementRefuse("Montant invalide. Exemple : 12,50")
    centimes = int(Decimal(saisie.replace(",", ".")) * 100)
    if centimes <= 0:
        raise VirementRefuse("Le montant doit être supérieur à 0.")
    return centimes


def identifiant_depuis_formulaire(valeur):
    if not ID_RE.fullmatch(valeur or ""):
        raise VirementRefuse("Formulaire invalide.")
    return int(valeur)


def beneficiaires_pour_virement(user_id):
    conn, cursor = ouvrir_bdd()
    try:
        cursor.execute(
            "SELECT id, first_name AS prenom, last_name AS nom, target_account_id "
            "FROM beneficiaries WHERE user_id = ? AND target_account_id IS NOT NULL "
            "ORDER BY first_name, last_name",
            (user_id,),
        )
        return cursor.fetchall()
    finally:
        conn.close()


@app.route("/virement", methods=["GET", "POST"])
@login_required
def virement():
    user_id = session["user_id"]
    statut = 200
    if request.method == "POST":
        try:
            source = identifiant_depuis_formulaire(request.form.get("compte_source"))
            destination = identifiant_depuis_formulaire(request.form.get("destination"))
            montant = montant_en_centimes(request.form.get("montant", ""))
            effectuer_virement(user_id, source, destination, montant, request.form.get("motif", ""))
        except VirementRefuse as erreur:
            flash(str(erreur), "error")
            statut = 400
        else:
            flash("Virement effectué avec succès.", "success")
            return redirect(url_for("comptes"))
    return render_template(
        "virement.html",
        comptes=comptes_du_client(user_id),
        beneficiaires=beneficiaires_pour_virement(user_id),
        form=request.form,
        preselection=request.args.get("beneficiaire", type=int),
    ), statut


if __name__ == "__main__":
    app.run(debug=True)