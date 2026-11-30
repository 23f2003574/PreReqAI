# Deployment

```bash
docker build -t prereqai .
docker run --rm -p 127.0.0.1:8000:8000 -e PREREQAI_API_TOKEN="$(openssl rand -hex 24)" \
  --read-only --tmpfs /tmp -v prereqai-data:/data prereqai
```

- The image is built from `python:3.13-slim` pinned by digest and installs `requirements.lock` with `--require-hashes` (docs/dependencies.md). Update the digest with the base image's new one when you
  want a newer Python patch release: `docker buildx imagetools inspect python:3.13-slim`.
- The server runs as the unprivileged user `10001`. With `--read-only` the only writable places are `/data` (the volume: sessions, profiles, analysis and download caches) and `/tmp` (lock, slot, job,
  authentication and rate-limit files; a `--tmpfs`). The `/data` directory is created `0700` for that user, so a volume must be owned by uid 10001.
- Authentication is required by default (`PREREQAI_REQUIRE_AUTH=1`): without `PREREQAI_API_TOKEN` every `/api/` request answers 503. `/health` stays open and is the container's healthcheck.
- Other settings (`PREREQAI_RATE_*`, `PREREQAI_MAX_CONCURRENT_ANALYSES`, `PREREQAI_TRUSTED_HOSTS`, `PREREQAI_TRUSTED_PROXY`) are passed with `-e`; see the README's deployment settings.
