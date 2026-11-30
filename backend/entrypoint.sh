#!/bin/sh
set -e
# Wait for MySQL, apply migrations, seed roles/categories and the primary Administrator, then serve.
python - <<'PY'
import os, time
import sqlalchemy as sa
url = os.environ["DATABASE_URL"]
for i in range(90):
    try:
        sa.create_engine(url).connect().close()
        break
    except Exception as e:
        print("Waiting for the database…", e.__class__.__name__, flush=True)
        time.sleep(2)
else:
    raise SystemExit("The database is not reachable.")
PY
flask db upgrade
flask bootstrap
exec gunicorn -w "${GUNICORN_WORKERS:-3}" -b "0.0.0.0:${PORT:-8000}" --timeout 300 --access-logfile - wsgi:app
