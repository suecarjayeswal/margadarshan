"""
Connectivity test: one tool-call round-trip through the google-genai SDK using ADC.
Run with:  python test_gemma.py
Requires:  gcloud auth application-default login  (run once in your terminal)
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from dotenv import load_dotenv
load_dotenv()

from app.gemma_client import call_gemma, MODEL
GCP_PROJECT = "n/a (Ollama Cloud)"

TOOL_SCHEMA = {
    "function": {
        "name": "classify_weather",
        "description": "Classify weather condition from text.",
        "parameters": {
            "type": "object",
            "properties": {
                "condition": {
                    "type": "string",
                    "enum": ["SUNNY", "RAINY", "CLOUDY", "UNKNOWN"],
                    "description": "Weather condition",
                },
            },
            "required": ["condition"],
        },
    }
}


async def main():
    print(f"Testing Gemma tool call round-trip (model={MODEL}, project={GCP_PROJECT})...")
    try:
        result = await call_gemma(
            system_prompt="You are a weather classifier. Always call classify_weather.",
            user_text="It is raining heavily outside.",
            tool_schemas=[TOOL_SCHEMA],
        )
        print("Result:", result)
        if result.get("tool_calls"):
            print("[PASS] Tool call received:", result["tool_calls"])
        else:
            print("[WARN] No tool_calls — model returned text only.")
            print("Content:", result.get("content", "")[:200])
            if result.get("parsed_json"):
                print("[INFO] Parsed JSON fallback:", result["parsed_json"])
    except Exception as e:
        import traceback
        print(f"[FAIL] {type(e).__name__}: {e}")
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
