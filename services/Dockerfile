# One image for the API, the sync worker and the truck simulator
FROM python:3.14-slim

WORKDIR /app
COPY services/requirements.txt ./
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements.txt

COPY docker/setup/common.py services/*.py ./
RUN useradd --create-home crlp
USER crlp
ENV PYTHONUNBUFFERED=1
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--workers", "3"]
