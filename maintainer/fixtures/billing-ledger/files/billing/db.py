import pathlib
import sqlite3

MIGRATIONS_DIR = pathlib.Path(__file__).resolve().parent.parent / 'migrations'


def connect(path=':memory:'):
    conn = sqlite3.connect(path)
    conn.execute('PRAGMA foreign_keys = ON')
    return conn


def migrate(conn):
    conn.execute('CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY)')
    applied = {r[0] for r in conn.execute('SELECT version FROM schema_migrations')}
    for sql_file in sorted(MIGRATIONS_DIR.glob('*.sql')):
        ver = sql_file.stem
        if ver not in applied:
            conn.executescript(sql_file.read_text(encoding='utf-8'))
            conn.execute('INSERT INTO schema_migrations (version) VALUES (?)', (ver,))
    conn.commit()
