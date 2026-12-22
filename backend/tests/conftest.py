import os

os.environ.setdefault("APP_SECRET_KEY", "test-secret-key-0123456789abcdef0123456789abcdef")
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://seenmesh:seenmesh@localhost:5432/seenmesh_test")
os.environ.setdefault("ARTIFACTS_DIR", "/tmp/seenmesh-test-artifacts")
