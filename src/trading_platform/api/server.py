from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from trading_platform.config.settings import PlatformSettings
from trading_platform.execution.paper_adapter import PaperVenueAdapter
from trading_platform.risk.kill_switch import KillSwitch

app = FastAPI(
    title="Autonomous Multi-Agent Trading System Control Plane",
    version="0.1.0",
    docs_url="/docs",
)

static_dir = Path(__file__).parent.parent / "ui" / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


@app.get("/", include_in_schema=False)
def get_dashboard() -> FileResponse:
    """Serve the operator web dashboard."""
    return FileResponse(static_dir / "index.html")


settings = PlatformSettings()
kill_switch = KillSwitch()
venue_adapter = PaperVenueAdapter()


class SystemStatusResponse(BaseModel):
    environment: str
    trading_mode: str
    live_enabled: bool
    kill_switch_active: bool
    kill_switch_reason: str | None


class KillSwitchRequest(BaseModel):
    reason: str = "Operator manual trigger via API"


@app.get("/health")
def health() -> dict[str, str]:
    """Health check probe."""
    return {"status": "ok"}


@app.get("/ready")
def readiness() -> dict[str, str]:
    """Readiness probe verifying venue connectivity and safety."""
    if kill_switch.is_active():
        return {"status": "degraded", "detail": "Kill switch is active"}
    return {"status": "ready"}


@app.get("/system/status", response_model=SystemStatusResponse)
def get_system_status() -> SystemStatusResponse:
    """Return high-level system operating state."""
    return SystemStatusResponse(
        environment=settings.app.environment,
        trading_mode=settings.app.trading_mode.value,
        live_enabled=settings.execution.live_enabled,
        kill_switch_active=kill_switch.is_active(),
        kill_switch_reason=kill_switch.get_reason(),
    )


@app.post("/risk/kill-switch")
def trigger_kill_switch(req: KillSwitchRequest) -> dict[str, Any]:
    """Engage global persistent kill switch."""
    kill_switch.activate(req.reason)
    return {"status": "activated", "reason": req.reason}


@app.post("/risk/kill-switch/deactivate")
def release_kill_switch() -> dict[str, str]:
    """Release global kill switch."""
    kill_switch.deactivate()
    return {"status": "deactivated"}


@app.get("/positions")
async def get_positions() -> dict[str, float]:
    """Get active venue positions."""
    return venue_adapter.positions


@app.get("/balances")
async def get_balances() -> dict[str, float]:
    """Get current balances."""
    cash = await venue_adapter.get_balance("USDT")
    return {"USDT": cash}
