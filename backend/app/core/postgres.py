"""The one PostgreSQL version of every place an ERP or its tests run (owner decision 2026-12-30). The same number stands in
deploy/backup/Dockerfile and .github/workflows/ci.yml; tests/test_postgres_version.py compares them."""

VERSION = "17.12"
MAIN = 17
# How every database is made: the same order of texts on the Mac, on Windows, on GitHub and on a server, whatever the computer has.
NEW_DATABASE = "TEMPLATE template0 ENCODING 'UTF8' LOCALE_PROVIDER builtin LOCALE 'C.UTF-8'"
