FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    LEXICON_HOST=0.0.0.0 LEXICON_PORT=8000 LEXICON_DATA_DIR=/data
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY lexicon_companion ./lexicon_companion
RUN pip install --no-cache-dir . && useradd --create-home lexicon && mkdir -p /data && chown lexicon /data
USER lexicon
VOLUME ["/data"]
EXPOSE 8000
CMD ["lexicon-companion"]
