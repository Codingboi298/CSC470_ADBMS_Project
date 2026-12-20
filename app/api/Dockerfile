# One image for the API with the web app, the sync worker and the demo service
FROM node:24-alpine AS web
WORKDIR /web
COPY app/web/package.json app/web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY app/web/ ./
RUN npm run build

FROM python:3.14-slim

WORKDIR /app
COPY app/api/requirements.txt ./
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements.txt

COPY docker/setup/common.py app/api/*.py ./
# The Database lab shows the handed-in queries and the recorded results
COPY 02_Relational_SQL/02_advanced_queries.sql 04_Indexing_and_Optimization/baseline_queries.sql 04_Indexing_and_Optimization/optimized_queries.sql course/
COPY 07_Evidence_Appendix/logs/ course/logs/
COPY --from=web /web/dist/ web/
RUN useradd --create-home crlp
USER crlp
ENV PYTHONUNBUFFERED=1
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--workers", "3"]
