import os
import time
import httpx
from dotenv import load_dotenv

load_dotenv()

print("\n===== OLLAMA TEST =====")

try:
    start = time.perf_counter()
    response = httpx.post(
        "http://localhost:11434/api/generate",
        json={
            "model": "llama3.2:1b",
            "prompt": "What is 25 multiplied by 4?",
            "stream": False
        },
        timeout=120
    )
    response.raise_for_status()
    print("Response:", response.json()["response"])
    print("Latency:", round(time.perf_counter() - start, 2), "seconds")
    print("Status: SUCCESS")
except Exception as e:
    print("Status: FAILED")
    print(e)

print("\n===== GROQ TEST =====")

try:
    api_key = os.getenv("GROQ_API_KEY")

    if not api_key:
        raise ValueError("GROQ_API_KEY missing in .env")

    response = httpx.get(
        "https://api.groq.com/openai/v1/models",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=30
    )
    response.raise_for_status()

    print("Available models:")
    for model in response.json()["data"]:
        print("-", model["id"])

    print("Status: SUCCESS")
except Exception as e:
    print("Status: FAILED")
    print(e)
