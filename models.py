"""Database layer: connection helper, schema, User model, activity log."""
import os
import sqlite3
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

_BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get('DATA_DIR', os.path.join(_BASE, 'data'))
DB_PATH = os.path.join(DATA_DIR, 'receipts.db')


def get_db():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON')
    conn.execute('PRAGMA journal_mode = WAL')
    return conn


class User(UserMixin):
    def __init__(self, row):
        self.id = row['id']
        self.email = row['email']
        self.display_name = row['display_name']
        self.password_hash = row['password_hash']
        self.role = row['role']
        self.is_banned = bool(row['is_banned'])
        self.last_login = row['last_login']
        self.created_at = row['created_at']

    # Flask-Login: banned users are treated as inactive -> cannot log in / sessions die
    @property
    def is_active(self):
        return not self.is_banned

    @property
    def is_admin(self):
        return self.role == 'admin'

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @staticmethod
    def _from_row(row):
        return User(row) if row else None

    @staticmethod
    def get_by_id(user_id):
        conn = get_db()
        try:
            row = conn.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone()
        finally:
            conn.close()
        return User._from_row(row)

    @staticmethod
    def get_by_email(email):
        conn = get_db()
        try:
            row = conn.execute('SELECT * FROM users WHERE email=?', (email.lower(),)).fetchone()
        finally:
            conn.close()
        return User._from_row(row)

    @staticmethod
    def count():
        conn = get_db()
        try:
            return conn.execute('SELECT COUNT(*) FROM users').fetchone()[0]
        finally:
            conn.close()

    @staticmethod
    def create(email, display_name, password, role='user'):
        conn = get_db()
        try:
            cur = conn.execute(
                'INSERT INTO users (email, display_name, password_hash, role) VALUES (?,?,?,?)',
                (email.lower(), display_name, generate_password_hash(password), role))
            conn.commit()
            uid = cur.lastrowid
        finally:
            conn.close()
        return User.get_by_id(uid)


def init_db():
    conn = get_db()
    conn.executescript('''
        CREATE TABLE IF NOT EXISTS users (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            email         TEXT NOT NULL UNIQUE,
            display_name  TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            role          TEXT NOT NULL DEFAULT 'user',
            is_banned     INTEGER NOT NULL DEFAULT 0,
            last_login    TIMESTAMP,
            created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS receipts_eng (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            company_name   TEXT, date TEXT, items TEXT,
            subtotal REAL, tax REAL, gratuity REAL, total REAL,
            raw_text       TEXT,
            saved_datetime TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS receipts_tr (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            sirket_adi TEXT, vkn TEXT, tarih TEXT, saat TEXT, fis_no TEXT,
            urunler TEXT, toplam_kdv REAL, toplam_tutar REAL, raw_text TEXT,
            kayit_tarihi TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS activity_log (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id    INTEGER REFERENCES users(id) ON DELETE SET NULL,
            action     TEXT NOT NULL,
            detail     TEXT,
            ip_address TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_eng_user ON receipts_eng(user_id);
        CREATE INDEX IF NOT EXISTS idx_tr_user  ON receipts_tr(user_id);
        CREATE INDEX IF NOT EXISTS idx_act_user ON activity_log(user_id);
        CREATE INDEX IF NOT EXISTS idx_act_time ON activity_log(created_at);
    ''')
    conn.commit()
    conn.close()


def log_activity(user_id, action, detail='', ip_address=''):
    try:
        conn = get_db()
        conn.execute('INSERT INTO activity_log (user_id, action, detail, ip_address) VALUES (?,?,?,?)',
                     (user_id, action, detail[:500], ip_address))
        conn.commit()
        conn.close()
    except Exception as e:  # logging must never break a request
        print(f'[WARN] log_activity failed: {e}')
