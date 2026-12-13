FROM python:3.12-slim-bookworm
WORKDIR /opt/mitra
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg ca-certificates curl unzip && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && ffmpeg -filters 2>/dev/null | grep flite
RUN curl -fSL --retry 3 https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip -o model.zip && echo '30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498  model.zip' | sha256sum -c - && unzip -q model.zip && rm model.zip
RUN useradd --uid 10001 --create-home mitra && mkdir -p /data && chown mitra /data
COPY booking.py server.py index.html replay.html test_mitra.py ./
ENV DB=/data/service.sqlite PYTHONDONTWRITEBYTECODE=1 PORT=8080
USER mitra
RUN python -m unittest -q
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=45s CMD curl -fsS "http://localhost:$PORT/healthz" || exit 1
CMD ["python","server.py"]
