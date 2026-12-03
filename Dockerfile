# syntax=docker/dockerfile:1

# A multi-stage build: three stages in one file. Each FROM starts a new stage.
#
#   base     what the other two share
#   test     runs the whole test suite. If a test fails (or coverage is under 80%),
#            the build STOPS here and no image is produced.
#   runtime  the small image that actually runs the API. It cannot be built until
#            the test stage has passed (see the COPY --from=test line below).

# ---------------------------------------------------------------- base
FROM python:3.13-slim AS base

# Do not write .pyc files, and print logs straight away instead of buffering.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /srv

# ---------------------------------------------------------------- test
FROM base AS test

# The API tests need a real PostgreSQL. It is installed in THIS stage only, so it
# never ends up in the image that runs the API.
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql \
    && rm -rf /var/lib/apt/lists/*

# Dependencies first (cached until a requirements file changes), including pytest.
COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt

COPY alembic.ini pytest.ini .coveragerc ./
COPY app ./app
COPY tests ./tests
COPY scripts/run-tests.sh ./scripts/run-tests.sh

# THE GATE. This command exits with an error if any test fails or coverage drops
# below the floor in .coveragerc. A failing RUN step stops the whole build.
RUN sh scripts/run-tests.sh

# Only reached if the line above passed. The runtime stage copies this file, which
# is what forces Docker to run this stage at all.
RUN touch /srv/tests-passed

# ---------------------------------------------------------------- runtime
FROM base AS runtime

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Only what the running app needs. Tests and docs stay out (see .dockerignore).
COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app
COPY scripts ./scripts

# Without a line like this, Docker would see that nothing in this stage uses the
# test stage and skip it. Copying a file out of it makes the tests a requirement.
COPY --from=test /srv/tests-passed /srv/.tests-passed

# Do not run as root inside the container.
RUN useradd --create-home appuser && chown -R appuser /srv
USER appuser

# Documentation only: the app listens on 8000. Compose does the real port mapping.
EXPOSE 8000

# Migrate, then serve. See scripts/start.sh.
CMD ["./scripts/start.sh"]
