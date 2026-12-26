"""Development server entrypoint."""

import os
from .application import create_app


def main():
    app = create_app()
    socketio = app.extensions["socketio"]
    host = os.environ.get("SCORE_HOST", "127.0.0.1")
    port = int(os.environ.get("SCORE_PORT", "5106"))
    socketio.run(app, host=host, port=port, allow_unsafe_werkzeug=True)


if __name__ == "__main__":
    main()
