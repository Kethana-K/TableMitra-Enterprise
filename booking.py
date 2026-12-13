"""One simulated dinner service per IST business date. No caller identifiers."""

import re
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo
from uuid import uuid4
from contextlib import closing

SIZES = [2, 2, 4, 4, 6, 6]
OCCUPIED = {6: [0, 2], 7: [2, 3, 4, 5], 8: [0, 3, 5], 9: [1, 2], 10: [0]}
NUMBERS = "zero one two three four five six seven eight nine ten".split()
WELCOME = (
    "Welcome to Table Mitra. For this dinner demo, how many guests, and what time?"
)


class Desk:
    def __init__(self, db):
        self.db = db
        self.day = datetime.now(ZoneInfo("Asia/Kolkata")).date().isoformat()
        self.key = uuid4().hex
        self.n = self.hour = self.pending = None
        with closing(sqlite3.connect(db)) as c:
            c.executescript(
                """CREATE TABLE IF NOT EXISTS seats(
              day TEXT, hour INTEGER, seat INTEGER, party INTEGER, id TEXT UNIQUE,
              PRIMARY KEY(day,hour,seat));
              CREATE TABLE IF NOT EXISTS alerts(day TEXT, kind TEXT, id TEXT UNIQUE);"""
            )

    def respond(self, text):
        if text.strip().lower() in ("repeat", "say that again"):
            return getattr(self, "last", WELCOME)
        self.last = self._turn(text)
        return self.last

    def _turn(self, text):
        with closing(sqlite3.connect(self.db, timeout=5)) as c, c:
            c.execute("BEGIN IMMEDIATE")
            old = c.execute(
                "SELECT party,hour FROM seats WHERE id=?", (self.key,)
            ).fetchone()

            def available(h, n):
                busy = set(OCCUPIED[h])
                busy.update(
                    r[0]
                    for r in c.execute(
                        "SELECT seat FROM seats WHERE day=? AND hour=? AND id<>?",
                        (self.day, h, self.key),
                    )
                )
                return next(
                    (i for i, s in enumerate(SIZES) if s >= n and i not in busy), None
                )

            def reset():
                self.pending = self.n = self.hour = None

            t = text.lower().strip(" .?!")
            if re.search(r"allerg|peanut|staff|human", t):
                kind = "allergy" if re.search("allerg|peanut", t) else "help"
                c.execute(
                    "INSERT OR REPLACE INTO alerts VALUES(?,?,?)",
                    (self.day, kind, self.key),
                )
                reset()
                return (
                    "I flagged the allergy for staff. Please check with the chef before ordering."
                    if kind == "allergy"
                    else "I added a request to the demo staff queue."
                )
            if "menu" in t or "coffee" in t:
                self.pending = None
                return "Ghee dosa, 120 rupees. Paneer biryani, 240. Filter coffee, 70."
            if t in ("no", "stop", "no thanks", "never mind"):
                reset()
                return "No changes made."
            if t in ("cancel", "cancel booking", "cancel my booking"):
                reset()
                if not old:
                    return "No reservation to cancel."
                self.pending = "cancel"
                return f"Cancel the table at {old[1]} P M? Say confirm or no."
            if t in ("yes", "yes please", "confirm", "confirm booking"):
                if self.pending == "cancel" and old:
                    c.execute("DELETE FROM seats WHERE id=?", (self.key,))
                    reset()
                    return "Reservation cancelled."
                if self.pending != "book":
                    return "Please choose a time first."
                seat = available(self.hour, self.n)
                self.pending = None
                if seat is not None:
                    c.execute(
                        """INSERT INTO seats VALUES(?,?,?,?,?)
                       ON CONFLICT(id) DO UPDATE SET hour=excluded.hour,
                       seat=excluded.seat,party=excluded.party""",
                        (self.day, self.hour, seat, self.n, self.key),
                    )
                    message = (
                        f"Confirmed for {self.n} at {self.hour} P M. Table {seat+1}."
                    )
                    reset()
                    return message
            else:
                self.pending = None
                if re.search(r"half|quarter|tomorrow|morning|\bam\b|:|\[unk\]", t):
                    return "Please use whole hours from six to ten P M. Try again."
                tokens = t.split()
                nums = [
                    NUMBERS.index(w) if w in NUMBERS else int(w)
                    for w in tokens
                    if w in NUMBERS or w.isdigit()
                ]
                if len(nums) == 2:
                    if t.startswith("at ") or " for " in t and " at " not in t:
                        self.hour, self.n = nums
                    else:
                        self.n, self.hour = nums
                elif len(nums) == 1:
                    if re.search(r"guest|people|party|\bfor\b", t):
                        self.n = nums[0]
                    elif (
                        self.n
                        or old
                        or nums[0] > 6
                        or re.search(r"\bat\b|\bto\b|p m", t)
                    ):
                        self.hour = nums[0]
                    else:
                        self.n = nums[0]
                else:
                    return "Say, four guests at seven. Or say menu."
                if old:
                    if self.n is None:
                        self.n = old[0]
                    if self.hour is None:
                        self.hour = old[1]
                if self.n is None or not 1 <= self.n <= 6:
                    self.n = None
                    return "How many guests, from one to six?"
                if self.hour not in OCCUPIED:
                    self.hour = None
                    return "Choose six, seven, eight, nine or ten P M."
                if old and (self.n, self.hour) == old:
                    reset()
                    return (
                        f"Your table for {old[0]} at {old[1]} P M is already confirmed."
                    )
                if available(self.hour, self.n) is not None:
                    self.pending = "book"
                    if old:
                        return f"Move your booking to {self.hour} P M for {self.n}? Say confirm or no."
                    return f"Table for {self.n} at {self.hour} P M. Say confirm or no."
            slots = sorted(
                (
                    h
                    for h in OCCUPIED
                    if available(h, self.n) is not None
                    and not (old and (self.n, h) == old)
                ),
                key=lambda h: (abs(h - self.hour), -h),
            )
            if not slots:
                reset()
                return "No tables available for that group. Existing reservations are unchanged."
            prefix = f"Your table at {old[1]} P M is safe. " if old else ""
            return (
                prefix
                + f"No table for {self.n} at {self.hour}. Try "
                + " or ".join(str(h) + " P M" for h in slots[:2])
                + "."
            )
