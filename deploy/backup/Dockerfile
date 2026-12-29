# PostgreSQL with the backup program of one instance. The database and its backup use the same image, so a copy can be started for the
# nightly test and for a recovery with exactly the version it was made with.
# The packages of the system for these tools are years old and have known weaknesses: current ones, built here or by their makers.
FROM golang:1.27-bookworm AS tools
RUN CGO_ENABLED=0 GOBIN=/out go install filippo.io/age/cmd/age@v1.4.0 \
 && CGO_ENABLED=0 GOBIN=/out go install filippo.io/age/cmd/age-keygen@v1.4.0 \
 && CGO_ENABLED=0 GOBIN=/out go install github.com/tianon/gosu@1.20
FROM rclone/rclone:1.76.1 AS copier

FROM postgres:17.12-bookworm
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 zstd ca-certificates \
 && rm -rf /var/lib/apt/lists/*
COPY --from=tools /out/ /usr/local/bin/
COPY --from=copier /usr/local/bin/rclone /usr/local/bin/rclone
COPY backup.py /usr/local/bin/erp-backup
RUN chmod 755 /usr/local/bin/erp-backup && mkdir -p /spool /state /work && chown postgres:postgres /spool /state /work
