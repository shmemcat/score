"""Production WSGI entrypoint."""

from .application import create_app

app = create_app()
