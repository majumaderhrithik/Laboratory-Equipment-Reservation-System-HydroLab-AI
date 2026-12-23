"""Local SQLite storage; all lab records are fictional demo data."""
import os, sqlite3, json
from pathlib import Path
from contextlib import contextmanager
ROOT=Path(__file__).resolve().parent
SCHEMA="""
CREATE TABLE IF NOT EXISTS equipment(
 code TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL,
 location TEXT NOT NULL, max_hours INTEGER NOT NULL CHECK(max_hours BETWEEN 1 AND 12),
 open_hour INTEGER NOT NULL, close_hour INTEGER NOT NULL,
 aliases TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL CHECK(status IN ('available','maintenance','retired')),
 CHECK(open_hour>=0 AND close_hour<=23 AND open_hour<close_hour));
CREATE TABLE IF NOT EXISTS reservations(
 id INTEGER PRIMARY KEY, equipment_code TEXT NOT NULL REFERENCES equipment(code),
 owner TEXT NOT NULL, purpose TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'booked' CHECK(status IN ('booked','in_use','completed','cancelled')),
 created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS reservations_by_asset ON reservations(equipment_code,start,end,status);
CREATE TABLE IF NOT EXISTS experiments(
 id INTEGER PRIMARY KEY, reservation_id INTEGER NOT NULL UNIQUE REFERENCES reservations(id),
 check_in TEXT NOT NULL, check_out TEXT, condition TEXT, observations TEXT);
CREATE TABLE IF NOT EXISTS repairs(
 id INTEGER PRIMARY KEY, equipment_code TEXT NOT NULL REFERENCES equipment(code),
 reporter TEXT NOT NULL, description TEXT NOT NULL, severity TEXT NOT NULL CHECK(severity IN ('minor','major')),
 status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','in_progress','resolved')),
 created_at TEXT NOT NULL, resolved_at TEXT);
CREATE TABLE IF NOT EXISTS agent_log(
 id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, session TEXT NOT NULL,
 mode TEXT NOT NULL, input TEXT NOT NULL, trace TEXT NOT NULL, reply TEXT NOT NULL);
"""
class Database:
    def __init__(self,path=None):
        self.path=Path(path or os.environ.get('LAB_DB',ROOT/'data'/'hydrolab.db'))
        self.path.parent.mkdir(parents=True,exist_ok=True)
    @contextmanager
    def connect(self,write=False):
        c=sqlite3.connect(self.path,timeout=10)
        c.row_factory=sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON')
        try:
            if write: c.execute('BEGIN IMMEDIATE')
            yield c
            if write: c.commit()
        except BaseException:
            c.rollback(); raise
        finally: c.close()
    def init(self):
        with self.connect() as c: c.executescript(SCHEMA)
        with self.connect(True) as c:
            if c.execute('SELECT COUNT(*) FROM equipment').fetchone()[0]==0:
                rows=json.loads((ROOT/'data'/'equipment.json').read_text())
                for e in rows:
                    c.execute('INSERT INTO equipment VALUES(?,?,?,?,?,?,?,?,?)',(e['code'],e['name'],e['category'],e['location'],e['limit'],e['opens'],e['closes'],json.dumps(e['aliases']),e['status']))
                c.execute("INSERT INTO repairs(equipment_code,reporter,description,severity,created_at) VALUES('HL-07','Demo technician','Simulated pump inspection','major','2026-01-01 09:00')")
