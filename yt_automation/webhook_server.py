"""
Wealth Orbit YT Script Automation — Webhook Server
POST /wealth-orbit  → picks next pending title, spawns script generation, returns job_id
GET  /jobs/{job_id} → poll for status + results
GET  /queue         → see pending / done counts
GET  /health        → liveness check
"""

import asyncio
import json
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse

BASE_DIR = Path(__file__).parent
QUEUE_FILE  = BASE_DIR / "queue" / "wealth_orbit.json"
JOBS_DIR    = BASE_DIR / "jobs"
JOBS_DIR.mkdir(exist_ok=True)

app = FastAPI(title="YT Script Automation", version="1.0.0")


# ── Queue helpers ──────────────────────────────────────────────────────────────

def _load_queue() -> dict:
    return json.loads(QUEUE_FILE.read_text())

def _save_queue(data: dict) -> None:
    QUEUE_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False))

def _next_pending(queue: dict) -> int | None:
    """Return index of first title with status == 'pending', or None."""
    for i, item in enumerate(queue["titles"]):
        if item["status"] == "pending":
            return i
    return None


# ── Job helpers ────────────────────────────────────────────────────────────────

def _write_job(job_id: str, payload: dict) -> None:
    (JOBS_DIR / f"{job_id}.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False)
    )

def _read_job(job_id: str) -> dict | None:
    p = JOBS_DIR / f"{job_id}.json"
    if not p.exists():
        return None
    return json.loads(p.read_text())


# ── Background generation task ─────────────────────────────────────────────────

async def _generate(job_id: str, title: str, word_count: int) -> None:
    _write_job(job_id, {
        "job_id": job_id,
        "channel": "Wealth Orbit",
        "title": title,
        "status": "running",
        "started_at": datetime.now(timezone.utc).isoformat(),
    })

    try:
        proc = await asyncio.create_subprocess_exec(
            "python3",
            str(BASE_DIR / "generate_script.py"),
            "wealth_orbit",
            job_id,
            title,
            str(word_count),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=720)

        if proc.returncode != 0:
            raise RuntimeError(stderr.decode().strip() or "generate_script.py exited non-zero")

        result = json.loads(stdout.decode().strip())

        # Mark the queue entry done
        queue = _load_queue()
        for item in queue["titles"]:
            if item["title"] == title:
                item["status"] = "done"
                item["doc_url"] = result.get("doc_url")
                item["job_id"] = job_id
                break
        _save_queue(queue)

        _write_job(job_id, {
            "job_id": job_id,
            "channel": "Wealth Orbit",
            "title": title,
            "status": "completed",
            "started_at": result.get("started_at"),
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "doc_url": result.get("doc_url"),
            "script_path": result.get("script_path"),
            "word_count": result.get("word_count"),
        })

    except Exception as exc:
        _write_job(job_id, {
            "job_id": job_id,
            "channel": "Wealth Orbit",
            "title": title,
            "status": "failed",
            "error": str(exc),
            "failed_at": datetime.now(timezone.utc).isoformat(),
        })
        # Put the title back to pending so it can be retried
        queue = _load_queue()
        for item in queue["titles"]:
            if item["title"] == title and item["status"] == "processing":
                item["status"] = "pending"
                item["job_id"] = None
                break
        _save_queue(queue)


# ── Routes ─────────────────────────────────────────────────────────────────────

@app.post("/wealth-orbit", summary="Trigger next pending Wealth Orbit script")
async def trigger_wealth_orbit():
    queue = _load_queue()
    idx = _next_pending(queue)

    if idx is None:
        return JSONResponse(
            status_code=200,
            content={"status": "nothing_pending", "message": "All titles are done."},
        )

    item = queue["titles"][idx]
    job_id = uuid.uuid4().hex[:10]

    # Reserve the title so concurrent requests don't double-process
    item["status"] = "processing"
    item["job_id"] = job_id
    _save_queue(queue)

    # Fire and forget
    asyncio.create_task(_generate(job_id, item["title"], item["word_count"]))

    return {
        "status": "accepted",
        "job_id": job_id,
        "title": item["title"],
        "poll_url": f"/jobs/{job_id}",
        "message": "Script generation started. Poll /jobs/{job_id} for status.",
    }


@app.get("/jobs/{job_id}", summary="Poll job status")
async def get_job(job_id: str):
    job = _read_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.get("/queue", summary="View queue summary")
async def get_queue():
    queue = _load_queue()
    counts = {"pending": 0, "processing": 0, "done": 0}
    for item in queue["titles"]:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    return {
        "channel": queue["channel"],
        "total": len(queue["titles"]),
        **counts,
        "next_pending": next(
            (t["title"] for t in queue["titles"] if t["status"] == "pending"), None
        ),
    }


@app.get("/health")
async def health():
    return {"status": "ok", "timestamp": datetime.now(timezone.utc).isoformat()}
