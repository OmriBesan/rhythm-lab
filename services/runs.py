"""One latest result per browser session, shared by local WSGI workers."""
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

LIFETIME = 3600


def save(path, key, result):
    Path(path).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    now = time.time()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS runs '
                   '(id TEXT PRIMARY KEY, expires REAL, data TEXT)')
        db.execute('DELETE FROM runs WHERE expires <= ?', (now,))
        db.execute('INSERT OR REPLACE INTO runs VALUES (?, ?, ?)',
                   (key, now + LIFETIME, json.dumps(result, allow_nan=False)))


def read(path, key):
    if not key or not Path(path).is_file():
        return None
    with closing(sqlite3.connect(path)) as db:
        row = db.execute('SELECT data FROM runs WHERE id = ? AND expires > ?',
                         (key, time.time())).fetchone()
    return json.loads(row[0]) if row else None
