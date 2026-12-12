#!/bin/sh
set -eu
case "${1:-api}" in
  api)
    alembic upgrade head
    python -m app.catalog.sync
    exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --proxy-headers
    ;;
  worker)
    exec python -m app.worker.main
    ;;
  *)
    exec "$@"
    ;;
esac
