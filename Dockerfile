FROM python:3.12-slim
WORKDIR /app
COPY game.py server.py ./
COPY public ./public
ENV PORT=8080 STATE_FILE=/data/state.json PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8080
CMD ["python", "server.py"]
