from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path


class Journal:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS decisions (
                id INTEGER PRIMARY KEY, observed_at TEXT NOT NULL,
                region TEXT NOT NULL, lot_id TEXT NOT NULL,
                item_id TEXT NOT NULL, name TEXT NOT NULL,
                eligible INTEGER NOT NULL, details TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS paper_positions (
                id INTEGER PRIMARY KEY, opened_at TEXT NOT NULL,
                region TEXT NOT NULL, lot_id TEXT NOT NULL,
                item_id TEXT NOT NULL, name TEXT NOT NULL,
                quantity INTEGER NOT NULL, cost INTEGER NOT NULL,
                target_unit INTEGER NOT NULL, variant TEXT NOT NULL,
                UNIQUE(region, lot_id)
            );
        """)

    def record(self, region, lot, decision, observed_at):
        self.db.execute(
            "INSERT INTO decisions(observed_at,region,lot_id,item_id,name,eligible,details) "
            "VALUES(?,?,?,?,?,?,?)",
            (observed_at.isoformat(), region, lot.lot_id, lot.item_id,
             lot.name, int(decision.eligible), json.dumps(asdict(decision), ensure_ascii=False)),
        )
        self.db.commit()

    def portfolio(self, region):
        rows = self.db.execute(
            "SELECT item_id, SUM(cost) FROM paper_positions WHERE region=? GROUP BY item_id",
            (region,),
        ).fetchall()
        exposure = dict(rows)
        return sum(exposure.values()), exposure

    def has_position(self, region, lot_id):
        return self.db.execute(
            "SELECT 1 FROM paper_positions WHERE region=? AND lot_id=?", (region, lot_id)
        ).fetchone() is not None

    def paper_buy(self, region, lot, decision, balance, reserve_fraction):
        if not decision.eligible:
            return False
        try:
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                spent = self.db.execute(
                    "SELECT COALESCE(SUM(cost),0) FROM paper_positions WHERE region=?", (region,)
                ).fetchone()[0]
                if spent + lot.buyout_price > balance * (1 - reserve_fraction):
                    return False
                cursor = self.db.execute(
                    "INSERT OR IGNORE INTO paper_positions "
                    "(opened_at,region,lot_id,item_id,name,quantity,cost,target_unit,variant) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (datetime.now(timezone.utc).isoformat(), region, lot.lot_id,
                     lot.item_id, lot.name, lot.quantity, lot.buyout_price,
                     decision.target_unit_price, lot.variant),
                )
                return cursor.rowcount == 1
        except sqlite3.Error:
            self.db.rollback()
            raise

    def positions(self, region):
        self.db.row_factory = sqlite3.Row
        rows = self.db.execute(
            "SELECT opened_at,name,quantity,cost,target_unit FROM paper_positions "
            "WHERE region=? ORDER BY id DESC LIMIT 500", (region,)
        ).fetchall()
        self.db.row_factory = None
        return [dict(row) for row in rows]

    def reset_paper(self, region):
        with self.db:
            self.db.execute("DELETE FROM paper_positions WHERE region=?", (region,))

    def close(self):
        self.db.close()
