# The web app in a container: `docker build -t fuck-data-brokers .`
#   docker run -p 8080:8080 -v fdb-data:/data fuck-data-brokers
# Then open http://localhost:8080/ : the first visit sets the app's password. Behind a proxy or DNS name,
# add -e FDB_UI_ALLOWED_HOSTS=that.name
# The tool needs nothing but Python itself, so the image is the stock interpreter plus the package.
FROM python:3.13-alpine

RUN adduser -D -H -u 1000 fdb && mkdir -p /data && chown 1000:1000 /data && chmod 700 /data

COPY --chown=0:0 src/fuck_data_brokers /app/fuck_data_brokers

ENV PYTHONPATH=/app \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp \
    FDB_HOME=/data/fdb

USER 1000
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=10s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=5)"
ENTRYPOINT ["python", "-m", "fuck_data_brokers"]
CMD ["ui", "--host", "0.0.0.0", "--port", "8080", "--no-browser"]
