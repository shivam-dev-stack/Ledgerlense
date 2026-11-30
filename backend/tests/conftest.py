import os

os.environ.update(
    {
        "POSTGRES_DB": "ledgerlens_test",
        "POSTGRES_USER": "ledgerlens_test",
        "POSTGRES_PASSWORD": "test-only",
        "POSTGRES_HOST": "localhost",
        "POSTGRES_PORT": "5432",
    }
)
