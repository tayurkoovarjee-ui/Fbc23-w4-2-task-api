#!/bin/sh
# Runs the whole test suite, with coverage. The Docker build calls this (see the
# Dockerfile), and you can run it by hand too.
#
# The API tests need a real PostgreSQL database. Two ways to get one:
#   1. Set TEST_DATABASE_URL yourself (see "Run the tests" in the README). This script
#      then just runs pytest.
#   2. Leave it unset. The script then starts the PostgreSQL that the Docker "test"
#      stage installs, makes a throwaway test database in it, and uses that.
#
# set -e: stop at the first failing command. set -u: an unset variable is an error.
# Both matter here, because a failed test run must stop the build.
set -eu

if [ -z "${TEST_DATABASE_URL:-}" ]; then
  PGVER=$(ls /etc/postgresql | head -n 1)
  pg_isready -q || pg_ctlcluster "$PGVER" main start
  until pg_isready -q; do sleep 1; done

  su postgres -c "psql -q -v ON_ERROR_STOP=1" <<'SQL'
DROP DATABASE IF EXISTS taskdb_test;
DROP ROLE IF EXISTS tester;
CREATE ROLE tester LOGIN PASSWORD 'tester';
CREATE DATABASE taskdb_test OWNER tester ENCODING 'UTF8' TEMPLATE template0;
SQL

  export TEST_DATABASE_URL="postgresql+psycopg://tester:tester@localhost:5432/taskdb_test"
fi

# exec replaces this script with pytest, so pytest's exit code is the script's exit code.
# Tests failing, or coverage under the 80% floor, both make it non-zero.
exec python -m pytest "$@"
