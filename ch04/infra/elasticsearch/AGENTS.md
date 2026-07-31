# Elasticsearch Runtime

This folder manages only the Chapter 4 Elasticsearch service. It is isolated
from sibling projects by the `ch04-rag-es-data` volume and default host port
`9202`.

## Start

Run these commands from this folder:

```bash
cp .env.example .env
docker compose pull
docker compose up -d
docker compose ps
curl -fsS http://127.0.0.1:9202/_cluster/health
```

Docker downloads the Elasticsearch image on the first `pull` or `up`. Docker
Desktop must be running before these commands are used. Change `CH04_ES_PORT`
in this folder's ignored `.env` only if port 9202 is occupied, then keep the
application's `ELASTICSEARCH_URL` aligned.

## Operations

```bash
docker compose logs -f elasticsearch
docker compose stop
docker compose down
```

`docker compose down` preserves indexed data in the named volume. Do not run
`docker compose down -v` unless the user explicitly requests deletion of all
Chapter 4 Elasticsearch data.
