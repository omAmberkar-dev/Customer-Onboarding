"""Development entry point: `python app.py` (Flask's server with the reloader). Production uses wsgi.py with gunicorn.

The application itself is built by portal.create_app() (portal/__init__.py)."""
import os

from portal import create_app

app = create_app()

if __name__ == "__main__":
    # Development only. Off unless FLASK_DEBUG=1: Werkzeug's debugger page can run arbitrary code, so it must be opted into.
    # PORT picks another port.
    app.run(host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "5000")), debug=os.getenv("FLASK_DEBUG", "0") == "1")
