import base64
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from aiohttp.test_utils import TestClient, TestServer
from server import Desk, make_app, RequestValidator, Model, speak


class BookingTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = tmp.name + "/test.sqlite"
        self.d = Desk(self.db)

    def rows(self):
        c = sqlite3.connect(self.db)
        try:
            return c.execute("select hour,party from seats").fetchall()
        finally:
            c.close()

    def test_race_for_last_table(self):
        # At eight only one table seats six.
        desks = [self.d, Desk(self.db)]
        for d in desks:
            self.assertIn("confirm", d.respond("six guests at eight"))
        with ThreadPoolExecutor(2) as pool:
            result = list(pool.map(lambda d: d.respond("confirm"), desks))
        self.assertEqual(sum("Confirmed" in r for r in result), 1)
        self.assertEqual(self.rows(), [(8, 6)])

    def test_move_and_cancel(self):
        r = self.d.respond
        self.assertIn("8 P M", r("table for four at seven"))
        r("eight")
        r("confirm")
        r("move to nine")
        r("no")
        self.assertEqual(self.rows(), [(8, 4)])
        r("move to nine")
        r("confirm")
        self.assertEqual(self.rows(), [(9, 4)])
        other = Desk(self.db)
        other.respond("cancel")
        other.respond("yes")
        self.assertEqual(self.rows(), [(9, 4)])
        r("cancel booking")
        r("confirm")
        self.assertEqual(self.rows(), [])

    def test_no_blind_confirmation(self):
        for words in [
            "yes",
            "four guests at seven",
            "confirm",
            "menu",
            "peanut allergy",
            "yes",
        ]:
            self.d.respond(words)
        self.assertEqual(self.rows(), [])

    def test_conflicting_move_keeps_old_reservation(self):
        a, b = self.d.respond, Desk(self.db).respond
        a("six guests at nine")
        a("confirm")
        a("move to eight")
        b("six guests at eight")
        b("confirm")
        self.assertIn("safe", a("confirm"))
        self.assertEqual(sorted(self.rows()), [(8, 6), (9, 6)])
        a("ten")
        a("confirm")
        self.assertEqual(sorted(self.rows()), [(8, 6), (10, 6)])

    def test_repeat_never_writes(self):
        r = self.d.respond
        offer = r("table for four at eight")
        self.assertEqual(r("repeat"), offer)
        self.assertFalse(self.rows())
        r("confirm")
        r("repeat")
        self.assertEqual(self.rows(), [(8, 4)])

    def test_allergy_interrupts_confirmation(self):
        r = self.d.respond
        r("table for four at eight")
        self.assertIn("chef", r("peanut allergy"))
        r("confirm")
        self.assertFalse(self.rows())

    def test_menu_disarms_cancellation(self):
        r = self.d.respond
        r("four guests at eight")
        r("confirm")
        r("cancel")
        r("menu")
        r("yes")
        self.assertEqual(self.rows(), [(8, 4)])

    def test_reject_unsupported_times(self):
        for bad in ["half past seven", "tomorrow", "four at 7:30", "[unk] eight"]:
            self.d.respond("four guests at eight")
            self.d.respond(bad)
            self.d.respond("confirm")
        self.assertFalse(self.rows())

    def test_many_callers(self):
        desks = [Desk(self.db) for i in range(24)]
        for d in desks:
            d.respond("six guests at eight")
        with ThreadPoolExecutor(8) as pool:
            result = list(pool.map(lambda d: d.respond("confirm"), desks))
        self.assertEqual(sum("Confirmed" in s for s in result), 1)
        self.assertEqual(self.rows(), [(8, 6)])


class Phone(unittest.IsolatedAsyncioTestCase):
    async def test_stream(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = "https://example.invalid"
            key = os.urandom(12).hex()

            def signed(path):
                return {
                    "X-Twilio-Signature": RequestValidator(key).compute_signature(
                        base + path, {}
                    )
                }

            model = Model(os.getenv("MODEL", "vosk-model-small-en-us-0.15"))
            app = make_app(base, key, model, tmp + "/test.sqlite")
            async with TestClient(TestServer(app)) as client:
                self.assertEqual((await client.get("/healthz")).status, 200)
                self.assertEqual((await client.get("/replay.html")).status, 200)
                self.assertEqual((await client.get("/")).status, 200)
                self.assertEqual(
                    (
                        await client.post(
                            "/voice",
                            headers=signed("/voice"),
                            data={"Called": "tampered"},
                        )
                    ).status,
                    403,
                )
                self.assertEqual((await client.post("/voice")).status, 403)
                self.assertEqual((await client.get("/stream")).status, 403)
                resp = await client.post("/voice", headers=signed("/voice"))
                self.assertIn("wss://example.invalid/stream", await resp.text())
                ws = await client.ws_connect("/stream", headers=signed("/stream"))
                await ws.send_json({"event": "start", "start": {"streamSid": "local"}})
                self.assertEqual((await ws.receive_json(timeout=10))["event"], "media")
                # A sustained voiced frame sequence must clear playback before silence.
                for utterance, expected in [
                    (
                        "four guests at seven",
                        "No table for 4 at 7. Try 8 P M or 6 P M.",
                    ),
                    ("eight", "Table for 4 at 8 P M. Say confirm or no."),
                    ("confirm", "Confirmed for 4 at 8 P M. Table 3."),
                ]:
                    data = speak(utterance) + bytes([255]) * 12000
                    for pos in range(0, len(data), 160):
                        await ws.send_json(
                            {
                                "event": "media",
                                "streamSid": "local",
                                "media": {
                                    "payload": base64.b64encode(
                                        data[pos : pos + 160]
                                    ).decode()
                                },
                            }
                        )
                        if pos == len(data) - 12000 - (len(data) - 12000) % 160:
                            self.assertEqual(
                                (await ws.receive_json(timeout=10))["event"], "clear"
                            )
                    event = await ws.receive_json(timeout=10)
                    if base64.b64decode(event["media"]["payload"]) != speak(expected):
                        self.fail("unexpected reply for " + utterance)
                for digit, expected in [
                    ("3", "Confirmed for 4 at 8 P M. Table 3."),
                    ("2", "No changes made."),
                    ("0", "I added a request to the demo staff queue."),
                ]:
                    await ws.send_json(
                        {
                            "event": "dtmf",
                            "streamSid": "local",
                            "dtmf": {"digit": digit},
                        }
                    )
                    self.assertEqual(
                        (await ws.receive_json(timeout=5))["event"], "clear"
                    )
                    response = await ws.receive_json(timeout=5)
                    self.assertTrue(
                        base64.b64decode(response["media"]["payload"])
                        == speak(expected)
                    )
                await ws.send_json({"event": "stop"})
                await ws.close()


if __name__ == "__main__":
    unittest.main()
