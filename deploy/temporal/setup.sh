#!/bin/sh
# One-shot setup run by the temporal-setup service: create Temporal's two Postgres databases,
# apply its schema (idempotent), then wait for the server and create the default namespace.
set -e

SCHEMA=/etc/temporal/schema/postgresql/v12

case "$1" in
  schema)
    for db in temporal temporal_visibility; do
      temporal-sql-tool --db "$db" create-database || echo "database $db already exists"
    done
    temporal-sql-tool --db temporal setup-schema -v 0.0 || true
    temporal-sql-tool --db temporal update-schema -d "$SCHEMA/temporal/versioned"
    temporal-sql-tool --db temporal_visibility setup-schema -v 0.0 || true
    temporal-sql-tool --db temporal_visibility update-schema -d "$SCHEMA/visibility/versioned"
    ;;
  namespace)
    i=0
    while [ "$i" -lt 60 ]; do
      if temporal operator namespace describe -n default --address temporal:7233 > /dev/null 2>&1; then
        echo "namespace default exists"; exit 0
      fi
      temporal operator namespace create -n default --retention 7d --address temporal:7233 && exit 0
      i=$((i + 1))
      sleep 2
    done
    echo "temporal did not come up" >&2
    exit 1
    ;;
  *)
    echo "usage: setup.sh schema|namespace" >&2
    exit 2
    ;;
esac
