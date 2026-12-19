"""The server entry point (`py backend/app.py`, and what the exe runs); the root app.py is only the dev launcher."""
from alaeh_backup.api import app
from alaeh_backup.runtime import serve

if __name__ == "__main__":
    serve()
