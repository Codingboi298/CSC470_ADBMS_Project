FROM python:3.14-slim

WORKDIR /app
COPY docker/setup/requirements.txt ./
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements.txt

COPY 02_Relational_SQL/*.sql 02_Relational_SQL/
COPY 04_Indexing_and_Optimization/recommended_indexes.sql 04_Indexing_and_Optimization/
COPY 03_Data_Generator/generate_dataset.py 03_Data_Generator/
COPY 06_Distributed_and_NoSQL/hub_*.sql 06_Distributed_and_NoSQL/
COPY docker/setup/*.py services/passwords.py ./

# The data volume takes its ownership from this folder
RUN useradd --create-home crlp && mkdir -p 03_Data_Generator/raw_data && chown -R crlp 03_Data_Generator
USER crlp
ENV PYTHONUNBUFFERED=1
CMD ["python", "setup.py"]
