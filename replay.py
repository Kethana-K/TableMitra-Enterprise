"""Generate a portable replay from two genuine local WebSocket sessions, no carrier."""

import asyncio, audioop, base64, json, os, sqlite3, subprocess, tempfile
from pathlib import Path
from unittest.mock import patch
from aiohttp.test_utils import TestServer, TestClient
import server


# No transcripts or hooks are enabled in the running server.
async def run(folder):
    with tempfile.TemporaryDirectory() as temp:
        db = temp + "/service.sqlite"
        origin = "https://example.invalid"
        secret = os.urandom(20).hex()
        model = server.Model(os.getenv("MODEL", "vosk-model-small-en-us-0.15"))
        app = server.make_app(origin, secret, model, db)
        trace = []
        ids = {}
        answers = []
        original = server.Desk.respond

        def record(desk, words):
            answer = original(desk, words)
            ids[desk.key] = current
            answers.append((words, answer))
            return answer

        def add(who, line, raw, caller):
            conn = sqlite3.connect(db)
            bookings = [
                dict(who=ids[k], hour=h, seat=s + 1, party=p)
                for k, h, s, p in conn.execute(
                    "select id,hour,seat,party from seats order by hour"
                )
            ]
            conn.close()
            pcm = audioop.ulaw2lin(raw, 2)
            (folder / f"{len(trace)}.raw").write_bytes(pcm)
            trace.append(
                dict(
                    who=who,
                    text=line,
                    source=caller,
                    bookings=bookings,
                    duration=len(raw) / 8000,
                )
            )

        with patch.object(server.Desk, "respond", record):
            async with TestClient(TestServer(app)) as client:
                sockets = {}
                for name in ("A", "B"):
                    signature = server.RequestValidator(secret).compute_signature(
                        origin + "/stream", {}
                    )
                    ws = await client.ws_connect(
                        "/stream", headers={"X-Twilio-Signature": signature}
                    )
                    sockets[name] = ws
                    await ws.send_json({"event": "start", "start": {"streamSid": name}})
                    msg = await ws.receive_json(timeout=20)
                    if name == "A":
                        add(
                            "Mitra",
                            server.WELCOME,
                            base64.b64decode(msg["media"]["payload"]),
                            name,
                        )
                for current, line in [
                    ("A", "six guests at seven"),
                    ("A", "nine"),
                    ("A", "confirm"),
                    ("A", "move to eight"),
                    ("B", "table for six at eight"),
                    ("B", "confirm"),
                    ("A", "confirm"),
                    ("A", "ten"),
                    ("A", "confirm"),
                ]:
                    ws = sockets[current]
                    voice = {"A": "rms", "B": "awb"}[current]
                    raw = subprocess.check_output(
                        [
                            "ffmpeg",
                            "-loglevel",
                            "error",
                            "-f",
                            "lavfi",
                            "-i",
                            f"flite=text='{line}':voice={voice}",
                            "-ar",
                            "8000",
                            "-f",
                            "mulaw",
                            "pipe:1",
                        ]
                    )
                    add(current, line, raw, current)
                    data = raw + bytes([255]) * 11200
                    for start in range(0, len(data), 160):
                        await ws.send_json(
                            {
                                "event": "media",
                                "streamSid": current,
                                "media": {
                                    "payload": base64.b64encode(
                                        data[start : start + 160]
                                    ).decode()
                                },
                            }
                        )
                    assert (await ws.receive_json(timeout=10))["event"] == "clear"
                    result = await ws.receive_json(timeout=15)
                    heard, answer = answers[-1]
                    print(current, line, heard, answer, flush=True)
                    assert heard == line, (line, heard)
                    add(
                        "Mitra",
                        answer,
                        base64.b64decode(result["media"]["payload"]),
                        current,
                    )
                for ws in sockets.values():
                    await ws.close()
        assert [(r["who"], r["hour"]) for r in trace[-5]["bookings"]] == [
            ("B", 8),
            ("A", 9),
        ]
        assert [(r["who"], r["hour"]) for r in trace[-1]["bookings"]] == [
            ("B", 8),
            ("A", 10),
        ]
        (folder / "trace.json").write_text(json.dumps(trace, indent=2))


if __name__ == "__main__":
    folder = Path("replay-output")
    folder.mkdir(exist_ok=True)
    asyncio.run(run(folder))
