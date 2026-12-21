FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY gamebot/ gamebot/

# Unprivileged: the manager only talks HTTP to the socket proxy, the bot only to Discord and the manager.
RUN useradd --system --uid 10001 --no-create-home app
USER app

ENTRYPOINT ["python", "-m", "gamebot"]
CMD ["manager"]
