#!/usr/bin/env bash
# ============================================================
#  build.sh - used by Render (or any similar host) and locally.
#  Usage: bash build.sh
# ============================================================
set -o errexit

echo "==> Installing dependencies..."
pip install -r requirements.txt

echo "==> Collecting static files..."
python manage.py collectstatic --no-input

echo "==> Running migrations..."
python manage.py migrate --no-input

echo "Done."
