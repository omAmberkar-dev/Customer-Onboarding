"""Production entry point: gunicorn --config gunicorn.conf.py wsgi:app (Azure App Service startup command)."""
from portal import create_app

app = create_app()
