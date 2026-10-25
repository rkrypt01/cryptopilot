import asyncio
import base64
import json
import os
from pathlib import Path
from typing import List

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from workflow.graph import workflow
from reporting.pdf_generator import generate_pdf

BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = BASE_DIR / "frontend"


def _load_local_env():
    env_file = BASE_DIR / ".env"
    if not env_file.is_file():
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and value:
            os.environ.setdefault(key, value)


_load_local_env()

app = FastAPI(title="CryptoPilot", version="1.0.0")
app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


class AnalyzeRequest(BaseModel):
    wallets: List[str] = Field(min_length=1, max_length=5)


@app.get("/", response_class=HTMLResponse)
async def home():
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/health")
async def health():
    return {"status": "ok", "service": "cryptopilot"}


@app.post("/api/analyze")
async def analyze(request: AnalyzeRequest):
    wallets = list(dict.fromkeys(w.strip() for w in request.wallets if w and w.strip()))
    if not wallets:
        raise HTTPException(status_code=400, detail="Enter at least one wallet address.")
    if len(wallets) > 5:
        raise HTTPException(status_code=400, detail="A maximum of five wallets is supported.")

    async def event_stream():
        try:
            state = {"wallets": wallets}
            stages = [
                ("market", "Market Intelligence Agent"),
                ("token", "Token Intelligence Agent"),
                ("risk", "Portfolio Risk Agent"),
                ("advisor", "Portfolio Analysis & Advisor Agent"),
            ]
            state_keys = {
                "market": "market",
                "token": "token_intelligence",
                "risk": "risk",
                "advisor": "advice",
            }
            completed = set()
            active = "market"

            yield "data: " + json.dumps({"type": "started", "message": "Analysis started"}) + "\n\n"
            yield "data: " + json.dumps({
                "type": "agent_started",
                "agent": "market",
                "label": stages[0][1],
                "message": f"{stages[0][1]} is running",
            }) + "\n\n"

            # LangGraph executes the four nodes in the sequential order defined in workflow/graph.py.
            async for snapshot in workflow.astream(state, stream_mode="values"):
                state = snapshot
                for event_key, label in stages:
                    if event_key == active and event_key not in completed and state_keys[event_key] in state:
                        yield "data: " + json.dumps({
                            "type": "agent_completed",
                            "agent": event_key,
                            "label": label,
                            "message": f"{label} completed",
                        }) + "\n\n"
                        completed.add(event_key)
                        next_stage = next((stage for stage in stages if stage[0] not in completed), None)
                        if next_stage:
                            active = next_stage[0]
                            yield "data: " + json.dumps({
                                "type": "agent_started",
                                "agent": active,
                                "label": next_stage[1],
                                "message": f"{next_stage[1]} is running",
                            }) + "\n\n"

            if len(completed) != len(stages):
                raise RuntimeError("The analysis workflow did not complete all agent stages.")

            yield "data: " + json.dumps({
                "type": "report_started",
                "message": "Generating your PDF report",
            }) + "\n\n"

            pdf_bytes = await asyncio.to_thread(generate_pdf, state)
            # Send the PDF directly to the browser; no server-side report copy is retained.
            pdf_base64 = base64.b64encode(pdf_bytes).decode("ascii")
            yield "data: " + json.dumps({
                "type": "completed",
                "message": "Your portfolio report is ready.",
                "filename": "cryptopilot-portfolio-report.pdf",
                "pdf_base64": pdf_base64,
            }) + "\n\n"

        except Exception as exc:
            # Do not send stack traces, wallet addresses, API responses or secrets to the browser.
            safe_message = str(exc)
            sensitive_terms = ("api key", "api_key", "authorization", "bearer ", "secret")
            if any(term in safe_message.lower() for term in sensitive_terms):
                safe_message = "An upstream service configuration or request error occurred. Check the server logs."
            yield "data: " + json.dumps({
                "type": "error",
                "message": safe_message[:350] or "Analysis failed. Please try again.",
            }) + "\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
