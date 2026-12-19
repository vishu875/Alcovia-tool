import os

from .server import serve

if __name__ == "__main__":
    serve(os.environ.get("DATA_DIR", "data"), os.environ.get("ACTIONS_LOG", "actions_log.jsonl"),
          int(os.environ.get("PORT", "8000")))
