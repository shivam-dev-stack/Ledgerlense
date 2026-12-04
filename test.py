from google import genai
import dotenv

dotenv.load_dotenv()
client = genai.Client(api_key=dotenv.get_key(".env", "GEMINI_API_KEY"))

for model in client.models.list():
    print(
        model.name,
        model.supported_actions
    )