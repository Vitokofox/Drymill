import os
from dotenv import load_dotenv

load_dotenv()
print("API_KEY:", os.getenv("API_KEY", ""))
print("ALLOW_CLIENT_KEY_ENDPOINT:", os.getenv("ALLOW_CLIENT_KEY_ENDPOINT", ""))
