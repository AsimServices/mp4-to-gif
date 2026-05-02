"""
generate_script.py  —  called by webhook_server.py as a subprocess

Usage:
    python3 generate_script.py <channel> <job_id> <title> <word_count>

Stdout: single JSON line with keys: doc_url, script_path, word_count, started_at
Stderr: error message on failure
Exit 0 = success, Exit 1 = failure
"""

import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR   = Path(__file__).parent
PROMPTS    = BASE_DIR / "prompts"
JOBS_DIR   = BASE_DIR / "jobs"
JOBS_DIR.mkdir(exist_ok=True)

CHANNEL_CONFIG = {
    "wealth_orbit": {
        "prompt_file": PROMPTS / "wealth_orbit.txt",
        "drive_folder": None,        # None = root; set a folder ID to organise
    },
}


def build_task_prompt(system_prompt: str, title: str) -> str:
    return f"""{system_prompt}

---

## YOUR TASK

Write the complete script for this title:

**{title}**

Follow every rule in the system prompt above without exception.

After you finish writing the full script, do the following using your available
Google Drive MCP tools:

1. Call `create_file` with:
   - title: the exact YouTube title above
   - textContent: the complete script (markdown)
   - contentMimeType: text/plain
   (Google Drive will auto-convert it to a Google Doc.)

2. On the very last line of your response, output EXACTLY this pattern
   (no other text on that line):

   RESULT_JSON: {{"doc_url": "<url or null>", "word_count": <integer>}}

   - If the Google Doc was created successfully, put its URL in doc_url.
   - If the MCP tool was unavailable or failed, put null for doc_url.
   - word_count must be the actual word count of the script you wrote.
"""


def run_claude(prompt: str, job_id: str) -> str:
    """Spawn claude -p and return the full stdout text."""
    result = subprocess.run(
        [
            "claude",
            "--print",
            "--dangerously-skip-permissions",
            "--output-format", "text",
            prompt,
        ],
        capture_output=True,
        text=True,
        timeout=720,            # 12 min hard limit
        cwd=str(BASE_DIR),
    )
    if result.returncode != 0:
        raise RuntimeError(f"claude exited {result.returncode}: {result.stderr.strip()}")
    return result.stdout


def parse_result_json(output: str) -> dict:
    """Extract the RESULT_JSON line from Claude's output."""
    match = re.search(r"RESULT_JSON:\s*(\{.*\})", output)
    if not match:
        return {"doc_url": None, "word_count": None}
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError:
        return {"doc_url": None, "word_count": None}


def extract_script(output: str) -> str:
    """Strip the RESULT_JSON line so the saved file is clean markdown."""
    return re.sub(r"\nRESULT_JSON:.*", "", output).strip()


def save_script(job_id: str, title: str, script: str) -> Path:
    job_dir = JOBS_DIR / job_id
    job_dir.mkdir(exist_ok=True)
    safe_name = re.sub(r"[^\w\s-]", "", title)[:60].strip().replace(" ", "_")
    script_path = job_dir / f"{safe_name}.md"
    script_path.write_text(script, encoding="utf-8")
    return script_path


def main():
    if len(sys.argv) < 5:
        print("Usage: generate_script.py <channel> <job_id> <title> <word_count>", file=sys.stderr)
        sys.exit(1)

    _, channel, job_id, title, word_count = sys.argv[:5]
    started_at = datetime.now(timezone.utc).isoformat()

    config = CHANNEL_CONFIG.get(channel)
    if config is None:
        print(f"Unknown channel: {channel}", file=sys.stderr)
        sys.exit(1)

    system_prompt = config["prompt_file"].read_text(encoding="utf-8")
    task_prompt   = build_task_prompt(system_prompt, title)

    output      = run_claude(task_prompt, job_id)
    meta        = parse_result_json(output)
    script_text = extract_script(output)
    script_path = save_script(job_id, title, script_text)

    result = {
        "started_at":  started_at,
        "doc_url":     meta.get("doc_url"),
        "script_path": str(script_path),
        "word_count":  meta.get("word_count"),
    }
    print(json.dumps(result))   # stdout → webhook_server.py reads this


if __name__ == "__main__":
    main()
