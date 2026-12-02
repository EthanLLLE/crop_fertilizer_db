"""Local Ollama JSON response helper."""

import json
import subprocess


def model_json(model, prompt):
    try:
        process = subprocess.run(
            ["ollama", "run", "--format", "json", model, prompt],
            text=True, capture_output=True,
            timeout=180, check=False,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Ollama timed out after 180 seconds for {model}") from None
    if process.returncode:
        detail = process.stderr.strip()
        raise RuntimeError(f"Ollama failed for {model}: {detail or process.returncode}")
    raw = process.stdout.strip()
    if raw.startswith("```") and raw.endswith("```"):
        raw = raw.split("\n", 1)[1][:-3].strip()
    return json.loads(raw)
