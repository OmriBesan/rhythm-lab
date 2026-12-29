"""Session-owned results, shared by local WSGI workers."""
import json
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

LIFETIME = 3600
PER_SESSION = 20
MAX_RUNS = 1000


def save(path, owner, result):
    # Keep the session prefix private. Only the random suffix goes in URLs.
    run_id = secrets.token_hex(16)
    Path(path).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    now = time.time()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS runs '
                   '(id TEXT PRIMARY KEY, expires REAL, data TEXT)')
        db.execute('DELETE FROM runs WHERE expires <= ?', (now,))
        db.execute('INSERT INTO runs VALUES (?, ?, ?)',
                   (owner + ':' + run_id, now + LIFETIME, json.dumps(result, allow_nan=False)))
        # SQLite rowids reflect insertion order, even for simultaneous tabs.
        db.execute('DELETE FROM runs WHERE rowid IN (SELECT rowid FROM runs '
                   'WHERE id GLOB ? ORDER BY rowid DESC LIMIT -1 OFFSET ?)',
                   (owner + ':*', PER_SESSION))
        db.execute('DELETE FROM runs WHERE rowid IN (SELECT rowid FROM runs '
                   'ORDER BY rowid DESC LIMIT -1 OFFSET ?)', (MAX_RUNS,))
    return run_id


def read(path, owner, run_id):
    if not owner or not Path(path).is_file():
        return None
    with closing(sqlite3.connect(path)) as db:
        row = db.execute('SELECT data FROM runs WHERE id = ? AND expires > ?',
                         (owner + ':' + run_id, time.time())).fetchone()
    return json.loads(row[0]) if row else None
