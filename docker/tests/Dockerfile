FROM docker:28.3-cli AS docker-cli

FROM python:3.14-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client \
    && rm -rf /var/lib/apt/lists/*
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
RUN pip install --no-cache-dir --disable-pip-version-check "psycopg[binary]==3.3.10" pymongo==4.20.3
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/project/docker/setup:/project/docker/tests:/project/services
WORKDIR /project
ENTRYPOINT ["python", "docker/tests/run.py"]
