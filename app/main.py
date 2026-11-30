import asyncio
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import (
    HTMLResponse,
    RedirectResponse,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

load_dotenv()

from app.bootstrap import TRACE_REPOSITORY, build_repair_service  # noqa: E402
from app.domain.models import RepairRequest, RepairTrace, TraceStatus  # noqa: E402
from app.observability import configure_logging  # noqa: E402
from app.orchestrator import propose_fix  # noqa: E402
from app.web.jobs import RepairJobManager  # noqa: E402
from eval import get_case, materialize_case  # noqa: E402

APP_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = APP_DIR.parent
configure_logging()

app = FastAPI(
    title="Verified Repair Clerk",
    description="Evidence-constrained, sandbox-verified Python repair.",
    version="0.2.0",
)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
templates = Jinja2Templates(directory=APP_DIR / "templates")
jobs = RepairJobManager(max_workers=int(os.getenv("REPAIR_WORKERS", "2")))


class LegacyRepairRequest(BaseModel):
    query: str
    namespace: Optional[str] = None


class IndexRequest(BaseModel):
    repo_path: str


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "traces": jobs.list(20),
            "default_repo": os.getenv(
                "PROJECT_REPO_PATH", str(PROJECT_ROOT / "demo_repo")
            ),
        },
    )


@app.get("/benchmark", response_class=HTMLResponse)
def benchmark(request: Request):
    report_path = PROJECT_ROOT / "reports" / "evaluation.json"
    report = (
        json.loads(report_path.read_text(encoding="utf-8"))
        if report_path.exists()
        else None
    )
    return templates.TemplateResponse(
        request,
        "benchmark.html",
        {"report": report},
    )


@app.post("/runs")
def start_run_form(
    repo_path: str = Form(...),
    bug_report: str = Form(...),
    pytest_output: str = Form(""),
    test_command: str = Form("python -m pytest -q"),
):
    repair_request = RepairRequest(
        repo_path=repo_path,
        bug_report=bug_report,
        pytest_output=pytest_output,
        test_command=_parse_test_command(test_command),
    )
    trace = jobs.start(repair_request)
    return RedirectResponse(f"/runs/{trace.id}", status_code=303)


@app.get("/demo/{case_id}")
def start_demo(case_id: str):
    try:
        case = get_case(case_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="demo case not found") from exc
    materialized = materialize_case(
        case,
        TRACE_REPOSITORY.database_path.parent / "demos",
        overwrite=True,
    )
    baseline = subprocess.run(
        [sys.executable, "-m", "pytest", "-q"],
        cwd=materialized.repo,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    repair_request = RepairRequest(
        repo_path=str(materialized.repo),
        bug_report=case.symptom,
        pytest_output=f"{baseline.stdout}\n{baseline.stderr}",
    )
    trace = jobs.start(repair_request)
    return RedirectResponse(f"/runs/{trace.id}", status_code=303)


@app.get("/runs/{trace_id}", response_class=HTMLResponse)
def run_page(request: Request, trace_id: str):
    trace = jobs.get(trace_id)
    if not trace:
        raise HTTPException(status_code=404, detail="trace not found")
    return templates.TemplateResponse(request, "run.html", {"trace": trace})


@app.post("/api/runs", response_model=RepairTrace, status_code=202)
def start_run(repair_request: RepairRequest):
    return jobs.start(repair_request)


@app.get("/api/runs", response_model=list[RepairTrace])
def list_runs(limit: int = 50):
    return jobs.list(limit)


@app.get("/api/runs/{trace_id}", response_model=RepairTrace)
def get_run(trace_id: str):
    trace = jobs.get(trace_id)
    if not trace:
        raise HTTPException(status_code=404, detail="trace not found")
    return trace


@app.get("/api/runs/{trace_id}/events")
async def run_events(trace_id: str):
    if not jobs.get(trace_id):
        raise HTTPException(status_code=404, detail="trace not found")

    async def stream():
        last_sequence = 0
        while True:
            trace = jobs.get(trace_id)
            if not trace:
                yield _sse({"type": "terminal", "status": "missing"})
                return
            for event in trace.events:
                if event.sequence > last_sequence:
                    yield _sse(
                        {
                            "type": "event",
                            "sequence": event.sequence,
                            "stage": event.stage,
                            "message": event.message,
                        }
                    )
                    last_sequence = event.sequence
            if trace.status in {TraceStatus.COMPLETED, TraceStatus.ERROR}:
                yield _sse({"type": "terminal", "status": trace.status.value})
                return
            await asyncio.sleep(0.35)

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.get("/api/runs/{trace_id}/markdown")
def export_markdown(trace_id: str):
    trace = jobs.get(trace_id)
    if not trace:
        raise HTTPException(status_code=404, detail="trace not found")
    return HTMLResponse(
        _trace_markdown(trace),
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="repair-{trace.id}.md"'},
    )


@app.post("/api/index")
def index_repository(request: IndexRequest):
    service = build_repair_service(request.repo_path)
    return service.index.index_repository(request.repo_path)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "model_configured": bool(os.getenv("OPENAI_API_KEY")),
        "trace_store": str(TRACE_REPOSITORY.database_path),
    }


@app.post("/repair")
def repair(request: LegacyRepairRequest):
    """Compatibility endpoint retained while callers migrate to /api/runs."""
    try:
        return propose_fix(request.query, namespace=request.namespace)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def _parse_test_command(command: str) -> list[str]:
    tokens = shlex.split(command)
    allowed = (
        tokens[:3] == ["python", "-m", "pytest"]
        or tokens[:3] == ["python3", "-m", "pytest"]
        or (tokens and tokens[0] == "pytest")
    )
    if not allowed or any(token in {";", "&&", "||", "|"} for token in tokens):
        raise HTTPException(
            status_code=422,
            detail="only direct pytest commands are allowed",
        )
    return tokens


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload)}\n\n"


def _trace_markdown(trace: RepairTrace) -> str:
    lines = [
        f"# Repair trace {trace.id}",
        "",
        f"- Status: {trace.decision.status.value if trace.decision else trace.status.value}",
        f"- Repository: `{trace.request.repo_path}`",
        f"- Model: `{trace.model}`",
        "",
        "## Diagnosis",
        "",
        trace.diagnosis.root_cause if trace.diagnosis else "No diagnosis.",
        "",
        "## Evidence",
        "",
    ]
    lines.extend(
        f"- `{item.id}` — `{item.file_path}:{item.start_line}-{item.end_line}`"
        for item in trace.evidence
    )
    if trace.final_patch:
        lines.extend(["", "## Verified diff", "", "```diff", trace.final_patch, "```"])
    if trace.decision and trace.decision.reason_codes:
        lines.extend(
            [
                "",
                "## Gate reasons",
                "",
                *[f"- `{reason}`" for reason in trace.decision.reason_codes],
            ]
        )
    return "\n".join(lines)
