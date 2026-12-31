# Family Hub

A self-hosted place for a family to share photos, files, messages and locations. Messages and locations are end-to-end encrypted with MLS. Photos and files run on Immich and Nextcloud behind the same passkey login.

Status: wip skeleton, services start and answer health checks but nothing real yet

See [docs/architecture.md](docs/architecture.md) for how it fits together.

## Run it locally

You need Docker.

```sh
docker compose up --build
```

Then open http://localhost:8080. Envoy routes `/api/identity/*` and `/api/messaging/*` to the Python services and everything else to the web client.

## Database changes

MySQL migrations live in `db/migrations`, written by hand. Compose applies them before the services start.

```sh
docker compose run --rm -u "$(id -u)" migrate alembic revision -m "what changed"   # then edit the new file
docker compose run --rm migrate                                                    # apply it
```
