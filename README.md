# TableMitra Enterprise

A restaurant reservation prototype for the Twilio Voice AI Hackathon, Track 1. Four free seats can still mean no table for four. Try the dinner rush and see why.

## Try it

Open index.html in Chrome or visit [the browser demo](https://kethana-k.github.io/TableMitra-Enterprise/). Select Start interactive demo. No payment or real guest data is needed.

1. Ask for four at 7 PM. Two two-seat tables are free, so the group is offered 8 or 6 PM.
2. Choose 8 PM and confirm. Ask to move to 9 PM. Say no and verify the old reservation is still present.
3. Ask about a peanut allergy. The demo raises a staff alert and does not guarantee safety.

Browser speech uses the Web Speech API with text fallback. English, Telugu and Hindi support varies by browser, installed voices and network. Speech may be processed by the browser's provider. The example audio is synthetic. The form sends nothing. The browser's in-memory floor plan and the phone backend are separate test environments.

## Phone backend status

Local integration tested with synthetic 8 kHz audio and signed mock requests. No live phone endpoint is provisioned. GitHub Pages serves the browser demo only. The phone implementation uses a local English Vosk recognizer, a constrained dialogue grammar, transactional inventory and Flite speech. It does not use a generative model.

    Signed Twilio POST /voice → TwiML Connect/Stream → signed WSS /stream
    μ-law → PCM → Vosk → booking.py → SQLite → Flite → μ-law → caller

Each connection controls its own reservation. A single simulated dinner service is keyed by IST date. Only the current call can change its reservation. No caller audio or phone numbers are stored by the Python app. Do not use for live restaurant operations. Alerts are records in SQLite only. Use a disposable database for testing. Short words may be misheard. Say “confirm” explicitly after checking the readback.

## Run and verify

Use Python 3.11 or 3.12 on Linux and FFmpeg compiled with the flite filter. The code uses audioop which is unavailable in Python 3.13. Install unzip and curl if needed.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
ffmpeg -filters 2>/dev/null | grep flite
curl -fLOS https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip
unzip -q vosk-model-small-en-us-0.15.zip
python -m unittest -v
```

Tests use no Twilio account, paid calling or external speech API. They cover contention for the final table, rescheduling, cancellation, ambiguous confirmations, signature checks and a full local WebSocket exchange.

## Optional live setup

Use a host with persistent disk and TLS termination, forwarding WebSocket upgrades to port 8080. Set PUBLIC_ORIGIN to its exact HTTPS origin with no path, TWILIO_AUTH_TOKEN through a private secret manager, and DB to a writable SQLite path. MODEL and PORT are optional. Run python server.py. Only if separately authorized for telecom charges, configure a dedicated Twilio voice number's incoming call webhook as POST to PUBLIC_ORIGIN/voice. Keep credentials off GitHub and out of client code. Check signatures and dial through the real carrier before claiming live support. Sessions time out after four minutes. No outbound calls are initiated.

## Credits

Code under MIT. Third-party assets retain their own terms. Outfit is embedded with its SIL Open Font License. Restaurant, coffee and food photographs are from Unsplash (photo IDs 1517248135467-4c7edcad34c4, 1509042239860-f550ce710b93, 1512621776951-a57141f2eefd). The English acoustic model is downloaded separately from the Vosk project. Sample venues are fictional. Development was assisted by ChatGPT.

## The last table under contention

[Play the two-caller replay](https://kethana-k.github.io/TableMitra-Enterprise/replay.html) or [inspect the architecture](architecture.svg). Select **Last table** and **Recovery** to see the conflict. The scripted callers use synthetic 8 kHz audio. Local clients sign requests using a random test key and send Twilio-shaped WebSocket events. The replay pairs the actual generated responses with database snapshots. A narrator, pauses and captions are added for clarity. The waveform is decorative. This is not evidence of live call latency.

Run `python replay.py` after setup to produce the underlying trace and raw 8 kHz mono signed 16-bit audio in replay-output/. The script fails if the recognized requests or key reservation transitions differ from expectations. The two calls overlap but confirmations are intentionally ordered. A separate concurrency test has 24 sessions compete for one slot. Each session has its own reservation key. The primary key (date, hour, table) prevents a second commit for the same slot. Use **confirm** to accept or **no** to decline. Keypad options during a call are 1 confirm, 2 decline, 3 repeat, 0 staff request. A staff request records a flag only.

## Local neural voice option

By default FFmpeg generates speech with Flite. To use the recorded replay's English voice, install piper-tts==1.3.0 and download both [LJ Speech medium model files](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/ljspeech/medium) together. Set PIPER_MODEL to the local .onnx path, with the matching .onnx.json beside it. The optional runtime and model are separate third-party dependencies. Keep PIPER_MODEL unset for the deterministic Flite unit tests. Vosk speech recognition uses a constrained grammar and can mishear short words. The energy threshold for early interruption still needs validation with telephone background noise.

## Container deployment

The Dockerfile uses Python 3.12 and the fallback Flite voice. It verifies the downloaded Vosk archive, runs tests and starts a non-root process. Build with `docker build -t tablemitra .` on a Linux AMD64 Docker host. Configure PUBLIC_ORIGIN and TWILIO_AUTH_TOKEN as runtime environment variables through your host's secret manager. Never place them in this repository. Use a single instance with a writable persistent volume at /data (UID 10001). Expose port 8080 through an HTTPS proxy with WebSocket support. Check GET /healthz and use POST /voice only after a live number is available. Do not expose the service with an unsigned demo bypass. Test the number and external signature validation before sharing it. The static site is independent of the container.
