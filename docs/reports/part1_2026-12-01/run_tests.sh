#!/bin/sh
# Runs inside a temporary container that shares the network of a temporary, empty PostgreSQL container.
pip install -q --root-user-action=ignore --disable-pip-version-check 'pytest>=8' 'httpx>=0.27' || exit 90
export ASTRA_DATABASE_URL=postgresql+psycopg2://astra:astra@localhost:5432/astra
i=0
until python -c "import psycopg2; psycopg2.connect('postgresql://astra:astra@localhost:5432/astra').close()" 2>/dev/null; do
  i=$((i + 1)); [ "$i" -gt 60 ] && echo "test database not ready" && exit 91; sleep 1
done
cd /src && python -m alembic upgrade head 2>&1 | tail -1
python -m pytest -o addopts= -p no:cacheprovider -q -rfEs --tb=short 2>&1 | tail -60
