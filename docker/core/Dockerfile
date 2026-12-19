FROM postgres:17.5-alpine

# The archive volume takes its ownership from this folder
RUN mkdir -p /archive/wal /archive/base && chown -R postgres:postgres /archive
COPY --chmod=755 backup.sh /usr/local/bin/backup.sh
