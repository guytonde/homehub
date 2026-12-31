# One-shot container: applies migrations, then exits.
# Compose runs it before the services; in Kubernetes it becomes a Job.
FROM python:3.14-slim
WORKDIR /db
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY alembic.ini ./
COPY migrations ./migrations
USER nobody
CMD ["alembic", "upgrade", "head"]
