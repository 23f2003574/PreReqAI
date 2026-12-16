# PreReqAI server image. The base image is pinned by digest (python:3.13-slim), the packages come from the hash-pinned requirements.lock, and the server runs as an unprivileged user
# with a read-only root filesystem: only /data (sessions, profiles, caches) and /tmp (lock and slot files) are written. See docs/deployment.md.
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv --without-pip /opt/venv  # no pip in the runtime venv: pip vendors urllib3 and msgpack, which the image scan reports
COPY requirements.lock /tmp/requirements.lock
RUN pip --python /opt/venv/bin/python install --require-hashes --only-binary=:all: -r /tmp/requirements.lock

# The code the product really loads, staged from backend/runtime_modules.json (python -m backend.runtime_image): not the tests, the evaluation harness or the packages no workflow imports.
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS stage
WORKDIR /src
COPY backend ./backend
RUN python -m backend.runtime_image stage /stage

FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
ENV PATH=/opt/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PREREQAI_REQUIRE_AUTH=1 \
    PREREQAI_SESSION_DIR=/data/sessions PREREQAI_PROFILE_DIR=/data/profiles PREREQAI_ANALYSIS_CACHE_DIR=/data/cache/analysis PREREQAI_CACHE_DIR=/data/cache/downloads \
    PREREQAI_JOBS_DIR=/tmp/prereqai-jobs PREREQAI_SLOTS_DIR=/tmp/prereqai-slots PREREQAI_AUTH_DIR=/tmp/prereqai-auth PREREQAI_RATE_DIR=/tmp/prereqai-rate
# The image scan (.github/workflows/security.yml) reports libzstd1 (fixed in Debian 13 as 1.5.7+dfsg-1+deb13u1) and openssl with libssl3t64 (CVE-2026-107494 and CVE-2026-124709, fixed in 3.5.10-1~deb13u1) and libc-bin with libc6 (CVE-2026-136270, fixed in 2.41-12+deb13u6) and login.defs (CVE-2026-150246, fixed in 1:4.17.5-0+deb13u1) in the pinned base: upgrade just those packages, and drop pip and setuptools, whose vendored libraries it also reports and which a read-only
# runtime never uses. Remove the apt line when the pinned digest is updated to one that carries the fix.
RUN apt-get update && apt-get install -y --only-upgrade libzstd1 libssl3t64 openssl libc6 libc-bin login.defs && rm -rf /var/lib/apt/lists/* \
    && python -m pip uninstall -y pip setuptools wheel
RUN useradd --system --uid 10001 --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin prereqai \
    && mkdir -p /data && chown prereqai:prereqai /data && chmod 0700 /data
COPY --from=build /opt/venv /opt/venv
WORKDIR /app
COPY --from=stage /stage/backend ./backend
COPY examples/prerequisites ./examples/prerequisites
USER 10001:10001
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"]
# Authentication is required by default: start the container with PREREQAI_API_TOKEN set, or the API answers 503 (set PREREQAI_REQUIRE_AUTH=0 only behind something that authenticates for you).
CMD ["python", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
