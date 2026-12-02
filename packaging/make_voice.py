# Generates the trailer narration segments using Microsoft Edge neural TTS.
# Run via make-voice.bat. Output: packaging\store-assets\voice\v1..v9.mp3
import asyncio
from pathlib import Path

import edge_tts

VOICE = "en-US-AndrewNeural"
RATE = "-4%"
OUT = Path(__file__).parent / "store-assets" / "voice"

SEGMENTS = {
    "v1": "Your documents contain things AI should never see. Client names. Contacts. Credentials.",
    "v2": "Set the policy once. List the names that must never reach an AI.",
    "v3": "One click. Files are converted, drawings are read, and sensitive data is stripped. All on your computer.",
    "v4": "Feature one: data sanitation. Client identities become anonymous tokens, while equipment tags and standards stay intact.",
    "v5": "Feature two: heavy files become clean, lightweight Markdown.",
    "v6": "Feature three: one search index, keyword and semantic, for you...",
    "v7": "...and for your AI. Claude and Codex connect automatically.",
    "v8": "Need the real names back? Un-redact locally, with your encrypted vault.",
    "v9": "Sanitizer. Safe documents for AI. Now on the Microsoft Store.",
}


async def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, text in SEGMENTS.items():
        c = edge_tts.Communicate(text, VOICE, rate=RATE)
        await c.save(str(OUT / f"{name}.mp3"))
        print(f"  {name}.mp3 done")


if __name__ == "__main__":
    asyncio.run(main())
    print("All narration segments generated.")
