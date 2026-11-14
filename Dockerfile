# Servis Rota Optimizasyonu — web uygulaması ve komut satırı tek imajda.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY pyproject.toml README.md cli.py web_calistir.py ./
COPY servis ./servis
COPY web ./web
RUN pip install -e .

# Senaryolar, sentetik örnek veri ve kayıtlı yol matrisleri: uygulama ağ
# olmadan, gerçek yol ağıyla çalışır.
COPY senaryolar ./senaryolar
COPY data ./data
COPY scripts ./scripts
RUN python scripts/tasarim_paketi.py

# Kod salt okunur kalır; çalışma zamanında yazılan her şey /veri altına gider.
RUN useradd --create-home --uid 10001 servis \
    && mkdir -p /veri/cikti /veri/planlar \
    && chown -R servis /veri
USER servis

# İmaj varsayılan olarak DIŞARIYA İSTEK ATMAZ: yol süreleri depodaki kayıtlı
# matristen gelir. Herkese açık bir demoda ziyaretçi tıklamalarının üçüncü
# taraf bir yönlendirme sunucusuna istek olarak yansıması istenmez. Kendi OSRM
# sunucunuz varsa: -e SERVIS_OSRM=acik -e OSRM_URL=http://...
ENV SERVIS_CIKTI_DIZINI=/veri/cikti \
    SERVIS_PLAN_DIZINI=/veri/planlar \
    SERVIS_DEMO=1 \
    SERVIS_OSRM=kapali \
    HOST=0.0.0.0 \
    PORT=8600
EXPOSE 8600

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8600') + '/saglik', timeout=3)"

CMD ["python", "web_calistir.py"]
