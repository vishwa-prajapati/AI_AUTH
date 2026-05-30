from groq import Groq
import os
from dotenv import load_dotenv
load_dotenv()
client = Groq(api_key=os.environ["GROQ_API_KEY"].split(",")[0].strip())
try:
    response = client.chat.completions.create(
        model="llama-3.1-8b-instant",
        messages=[{"role": "user", "content": "hi"}],
        max_tokens=6000
    )
    print("Success")
except Exception as e:
    print(f"Exception: {type(e).__name__}: {str(e)}")
