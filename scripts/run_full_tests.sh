#!/bin/sh
# Used by final_check.ps1 inside a temporary container with a temporary, empty database.
# The tests delete every table, so never run this with ASTRA's real database.
[ "$ASTRA_TEMP_DB" = "yes" ] || { echo "Refusing to run: use scripts/final_check.ps1"; exit 92; }
pip install -q --root-user-action=ignore --disable-pip-version-check 'pytest>=8' 'httpx>=0.27' || exit 90
export ASTRA_DATABASE_URL=postgresql+psycopg2://astra:astra@localhost:5432/astra
i=0
until python -c "import psycopg2; psycopg2.connect('postgresql://astra:astra@localhost:5432/astra').close()" 2>/dev/null; do
  i=$((i + 1))
  [ "$i" -gt 60 ] && { echo "The temporary database didn't start"; exit 91; }
  sleep 1
done
cd /src || exit 93
python -m alembic upgrade head > /tmp/migrate.txt 2>&1 || { tail -20 /tmp/migrate.txt; exit 94; }
python -m pytest -o addopts= -p no:cacheprovider -q -rfEs --tb=short > /tmp/tests.txt 2>&1
code=$?
tail -60 /tmp/tests.txt
exit $code
