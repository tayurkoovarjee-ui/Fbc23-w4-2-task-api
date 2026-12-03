"""Shared setup for every test.

The app reads its settings when it is imported, so these two variables must exist
before any test module imports it. setdefault means a real value (for example the
one in your .env) is left alone.
"""

import os

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://unused:unused@localhost:5432/unused")
os.environ.setdefault("JWT_SECRET", "test-secret-test-secret-test-secret-123")
