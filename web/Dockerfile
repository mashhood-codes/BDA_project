FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DATA_DIR=/data PORT=8000
WORKDIR /app
RUN groupadd --system retail && useradd --system --gid retail --home /app retail && mkdir /data && chown retail:retail /data
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=retail:retail . .
USER retail
EXPOSE 8000
VOLUME ["/data"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=3)" || exit 1
CMD ["gunicorn","--bind","0.0.0.0:8000","--workers","1","--threads","4","--timeout","90","app:app"]
