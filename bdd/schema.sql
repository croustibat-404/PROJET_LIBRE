CREATE TABLE IF NOT EXISTS users (
                                     id             INTEGER PRIMARY KEY AUTOINCREMENT,   -- identifiant interne pas exposé
                                     client_number  TEXT    NOT NULL UNIQUE,             -- identifiant PUBLIC de connexion
                                     first_name     TEXT    NOT NULL,
                                     last_name      TEXT    NOT NULL,
                                     email          TEXT    NOT NULL UNIQUE,
                                     phone          TEXT,                                -- facultatif : seule colonne sans NOT NULL
                                     password_hash  TEXT    NOT NULL,                    -- le hash
                                     created_at     TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Comptes bancaires : un client peut en avoir plusieurs
CREATE TABLE IF NOT EXISTS accounts (
                                        id              INTEGER PRIMARY KEY AUTOINCREMENT,
                                        user_id         INTEGER NOT NULL
                                        REFERENCES users(id) ON DELETE RESTRICT,   -- impossible de supprimer un client qui a des comptes, plus sécurisé que ON DELETE CASCADE
    type            TEXT    NOT NULL CHECK (type IN ('checking', 'savings')),
    account_number  TEXT    NOT NULL UNIQUE,
    balance_cents   INTEGER NOT NULL DEFAULT 0 CHECK (balance_cents >= 0),
    created_at      TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
    );

-- Bénéficiaires enregistrés par un client
CREATE TABLE IF NOT EXISTS beneficiaries (
                                             id          INTEGER PRIMARY KEY AUTOINCREMENT,
                                             user_id     INTEGER
                                             REFERENCES users(id) ON DELETE CASCADE,
    target_account_id INTEGER
    REFERENCES accounts(id) ON DELETE RESTRICT,
    first_name  TEXT    NOT NULL,
    last_name   TEXT    NOT NULL,
    iban        TEXT    NOT NULL, -- contient le account_number du compte destinataire
    bank_name   TEXT,                                          -- facultatif
    created_at  TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
    );

-- Virements entre comptes
CREATE TABLE IF NOT EXISTS transfers (
                                         id                    INTEGER PRIMARY KEY AUTOINCREMENT,
                                         from_account_id       INTEGER NOT NULL
                                         REFERENCES accounts(id) ON DELETE RESTRICT,
    to_account_id         INTEGER NOT NULL
    REFERENCES accounts(id) ON DELETE RESTRICT,
    amount_cents          INTEGER NOT NULL CHECK (amount_cents > 0),
    label                 TEXT,                                  -- motif, facultatif
    status                TEXT    NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'completed', 'rejected')),
    created_at            TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (from_account_id <> to_account_id)                     -- pas de virement vers soi-même
    );

CREATE INDEX IF NOT EXISTS idx_beneficiaries_user ON beneficiaries(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_transfers_from ON transfers(from_account_id, created_at);
CREATE INDEX IF NOT EXISTS idx_transfers_to   ON transfers(to_account_id, created_at);

-- Demandes de rendez-vous avec un conseiller
CREATE TABLE IF NOT EXISTS appointments (
                                            id              INTEGER PRIMARY KEY AUTOINCREMENT,
                                            user_id         INTEGER NOT NULL
                                            REFERENCES users(id) ON DELETE CASCADE,
    subject         TEXT    NOT NULL
    CHECK (subject IN ('compte', 'epargne', 'credit', 'carte', 'autre')),
    channel         TEXT    NOT NULL
    CHECK (channel IN ('agence', 'telephone', 'visio')),
    preferred_date  TEXT    NOT NULL,                            -- format AAAA-MM-JJ
    time_slot       TEXT    NOT NULL
    CHECK (time_slot IN ('matin', 'midi', 'apres-midi')),
    message         TEXT,                                        -- facultatif
    status          TEXT    NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'confirmed', 'cancelled')),
    created_at      TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
    );

CREATE INDEX IF NOT EXISTS idx_appointments_user ON appointments(user_id, created_at);

-- Actualités de la banque : page publique, remplies par seed.py
CREATE TABLE IF NOT EXISTS news (
                                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                                    title           TEXT    NOT NULL UNIQUE,             -- unique : seed.py peut être relancé sans doublon
    summary         TEXT    NOT NULL,                            -- texte court affiché dans les listes
    content         TEXT    NOT NULL,                            -- texte complet (page de détail)
    category        TEXT    NOT NULL
    CHECK (category IN ('carte', 'epargne', 'securite', 'banque')),
    published_at    TEXT    NOT NULL,                            -- format AAAA-MM-JJ
    created_at      TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
    );

CREATE INDEX IF NOT EXISTS idx_news_published ON news(published_at);

-- Plafonds de la carte d'un compte courant, modifiables par le client.
-- Pas de ligne pour un compte = plafonds par défaut de la banque (voir app.py).
CREATE TABLE IF NOT EXISTS account_limits (
    account_id              INTEGER PRIMARY KEY
                            REFERENCES accounts(id) ON DELETE CASCADE,
    payment_limit_cents     INTEGER NOT NULL CHECK (payment_limit_cents > 0),
    withdrawal_limit_cents  INTEGER NOT NULL CHECK (withdrawal_limit_cents > 0),
    updated_at              TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);