from dotenv import load_dotenv
import os

load_dotenv()

print("DB_ENGINE:", os.getenv("DB_ENGINE"))
print("POSTGRES_HOST:", os.getenv("POSTGRES_HOST"))
print("POSTGRES_PORT:", os.getenv("POSTGRES_PORT"))
print("POSTGRES_DB:", os.getenv("POSTGRES_DB"))
print("POSTGRES_USER:", os.getenv("POSTGRES_USER"))
print("DATABASE_URL:", os.getenv("DATABASE_URL"))