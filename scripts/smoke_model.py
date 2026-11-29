import os

import litellm
from dotenv import load_dotenv

load_dotenv()
model = os.getenv("TRACEFORGE_MODEL")

response = litellm.completion(
    model=model,
    messages=[{"role": "user", "content": "Say hello in exactly five words."}],
    max_tokens=50,
)

print(f"{model} -> {response.choices[0].message.content}")