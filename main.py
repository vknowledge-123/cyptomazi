"""
Uvicorn entrypoint shim.

This repo's FastAPI app lives in `app/main.py`. Keeping this `main.py` at the
repository root allows running:

  uvicorn main:app --reload
"""

from app.main import app  # noqa: F401

