FROM python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PRIVATEAI_DB=/data/privateai.sqlite3
WORKDIR /app
COPY server/requirements.txt server/requirements.txt
RUN python -m pip install --no-cache-dir -r server/requirements.txt && mkdir /data && chown 10001:10001 /data
COPY server/*.py server/
COPY server/migrations/ server/migrations/
COPY shared/*.py shared/
COPY admin/ admin/
USER 10001:10001
CMD ["python","-m","uvicorn","server.app:app","--host","0.0.0.0","--port","8000","--workers","1","--no-access-log","--no-proxy-headers","--limit-concurrency","128"]
