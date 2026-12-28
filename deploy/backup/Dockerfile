# PostgreSQL with the backup program of one instance. The database and its backup use the same image, so a copy can be started for the
# nightly test and for a recovery with exactly the version it was made with.
FROM postgres:16-bookworm
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 age rclone zstd ca-certificates \
 && rm -rf /var/lib/apt/lists/*
COPY backup.py /usr/local/bin/erp-backup
RUN chmod 755 /usr/local/bin/erp-backup && mkdir -p /spool /state /work && chown postgres:postgres /spool /state /work
