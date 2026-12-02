"""Public application entry point used by the server and desktop launcher."""
from alaeh_backup.api import app
from alaeh_backup.runtime import serve

if __name__ == "__main__":
    serve()
