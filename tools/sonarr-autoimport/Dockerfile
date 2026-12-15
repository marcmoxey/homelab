FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HEARTBEAT_FILE=/tmp/sonarr-autoimport.heartbeat \
    INTERVAL=900

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY sonarr_autoimport/ sonarr_autoimport/

# Run as an unprivileged user: the tool only talks HTTP, it never touches files.
RUN useradd --system --uid 10001 --no-create-home app
USER app

# Healthy = a pass finished within the last two intervals.
HEALTHCHECK --interval=5m --timeout=10s --start-period=2m \
  CMD python -c "import os,sys,time; f=os.environ['HEARTBEAT_FILE']; i=int(os.environ.get('INTERVAL','900')); sys.exit(0 if os.path.exists(f) and time.time()-os.path.getmtime(f) < 2*i+60 else 1)"

ENTRYPOINT ["python", "-m", "sonarr_autoimport"]
CMD ["--loop"]
