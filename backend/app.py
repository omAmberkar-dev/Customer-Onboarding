"""Development entry point: `python app.py` (Flask's server with the reloader). Production uses wsgi.py with gunicorn.

The application itself is built by portal.create_app() (portal/__init__.py)."""
import os

from portal import create_app

app = create_app()

if __name__ == "__main__":
    # Development only. FLASK_DEBUG=0 turns the debugger and reloader off; PORT picks another port.
    app.run(host=os.getenv("HOST", "127.0.0.1"), port=int(os.getenv("PORT", "5000")), debug=os.getenv("FLASK_DEBUG", "1") == "1")
