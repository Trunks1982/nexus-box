FROM docker.io/library/python:3.13-slim
WORKDIR /app
RUN pip install --no-cache-dir fastapi uvicorn httpx pyyaml zeroconf wyoming websockets tzdata numpy sherpa-onnx aioesphomeapi
# Stimm-Modell (NVIDIA NeMo TitaNet small, 40 MB)
RUN python -c "import urllib.request,hashlib; d=urllib.request.urlopen('https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/nemo_en_titanet_small.onnx').read(); assert hashlib.sha256(d).hexdigest()=='ad4a1802485d8b34c722d2a9d04249662f2ece5d28a7a039063ca22f515a789e'; open('/app/stimme.onnx','wb').write(d)"
# Satzende bei direkt verbundenen Sprachgeraeten (Silero VAD, 0,6 MB)
RUN python -c "import urllib.request,hashlib; d=urllib.request.urlopen('https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx').read(); assert hashlib.sha256(d).hexdigest()=='9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6'; open('/app/silero_vad.onnx','wb').write(d)"
COPY nexus_kern /app/nexus_kern
COPY regeln.yaml /app/regeln.yaml
ENV NEXUS_REGELN=/app/regeln.yaml
RUN mkdir /daten /models /steuerung && chown nobody /daten /models && chmod 700 /daten
VOLUME /daten
ENV NEXUS_DATEN=/daten
USER nobody
CMD ["python", "-m", "nexus_kern.server"]
