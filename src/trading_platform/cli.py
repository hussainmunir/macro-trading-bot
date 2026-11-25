"""Command-line interface for the Autonomous Multi-Agent Trading System."""

from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from trading_platform.common.models import Instrument, MarketType
from trading_platform.config.settings import load_config
from trading_platform.data.quality import DataQualityValidator
from trading_platform.data.replay import (
    export_fixture_jsonl,
    generate_synthetic_candles,
    read_fixture_jsonl,
)
from trading_platform.risk.kill_switch import KillSwitch
from trading_platform.simulation.backtest import BacktestEngine
from trading_platform.strategies.baseline import BaselineMomentumStrategy, BaseStrategy

app = typer.Typer(
    name="trading-platform",
    help="Autonomous Multi-Agent Trading System with Deterministic Risk Enforcement",
    no_args_is_help=True,
)
data_app = typer.Typer(help="Market data commands", no_args_is_help=True)
config_app = typer.Typer(help="Configuration management", no_args_is_help=True)
risk_app = typer.Typer(help="Risk management and kill-switch controls", no_args_is_help=True)

app.add_typer(data_app, name="data")
app.add_typer(config_app, name="config")
app.add_typer(risk_app, name="risk")
console = Console()


@config_app.command("validate")
def validate_config(
    config_path: Path = typer.Option(
        Path("config/paper.yaml"),
        "--config",
        "-c",
        help="Path to YAML configuration file",
    ),
) -> None:
    """Validate configuration file and enforce safety parameters."""
    try:
        cfg = load_config(config_path)
        console.print(
            f"[bold green][OK][/bold green] Configuration at [bold]{config_path}[/bold] is valid."
        )
        console.print(f"  * Environment: [cyan]{cfg.app.environment}[/cyan]")
        console.print(f"  * Trading Mode: [cyan]{cfg.app.trading_mode.value}[/cyan]")
        console.print(f"  * Live Enabled: [cyan]{cfg.execution.live_enabled}[/cyan]")
        console.print(
            f"  * Require Risk Approval: [cyan]{cfg.execution.require_risk_approval}[/cyan]"
        )
    except Exception as e:
        console.print(f"[bold red][ERROR] Configuration validation failed:[/bold red] {e}")
        raise typer.Exit(code=1) from e


@data_app.command("generate-fixture")
def generate_fixture(
    output_path: Path = typer.Option(
        Path("tests/fixtures/sample_market.jsonl"),
        "--output",
        "-o",
        help="Output fixture file path",
    ),
    candles: int = typer.Option(60, "--candles", "-n", help="Number of candles to generate"),
    symbol: str = typer.Option("BTC-USDT", "--symbol", "-s", help="Instrument symbol"),
) -> None:
    """Generate synthetic deterministic market data fixture."""
    events = generate_synthetic_candles(
        instrument_id=symbol,
        num_candles=candles,
    )
    export_fixture_jsonl(events, output_path)
    console.print(f"[bold green][OK][/bold green] Generated {len(events)} events to {output_path}")


@data_app.command("replay")
def replay_fixture(
    fixture_path: Path = typer.Option(
        Path("tests/fixtures/sample_market.jsonl"),
        "--fixture",
        "-f",
        help="Path to fixture JSONL file",
    ),
    max_age_ms: int = typer.Option(
        0,
        "--max-age-ms",
        help="Max age threshold in ms (0 to disable freshness check in replay)",
    ),
) -> None:
    """Replay market fixture data and validate quality, continuity, and value integrity."""
    if not fixture_path.exists():
        console.print(f"[bold red][ERROR] Fixture file does not exist:[/bold red] {fixture_path}")
        raise typer.Exit(code=1)

    console.print(f"[bold blue]Replaying fixture:[/bold blue] {fixture_path}")
    events = list(read_fixture_jsonl(fixture_path))

    validator = DataQualityValidator(max_age_ms=max_age_ms if max_age_ms > 0 else 999999999)
    report = validator.validate_stream(events)

    table = Table(title="Data Quality Assessment Report")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="bold")

    status_color = (
        "green"
        if report.status.value == "valid"
        else ("yellow" if report.status.value == "warning" else "red")
    )
    table.add_row("Status", f"[{status_color}]{report.status.value.upper()}[/{status_color}]")
    table.add_row("Total Events", str(report.total_events))
    table.add_row("Valid Events", str(report.valid_events))
    table.add_row("Duplicates", str(report.duplicate_count))
    table.add_row("Out of Order", str(report.out_of_order_count))
    table.add_row("Gaps Detected", str(report.gap_count))
    table.add_row("Invalid Values", str(report.invalid_value_count))

    console.print(table)

    if report.issues:
        console.print(f"\n[bold yellow]Issues Found ({len(report.issues)}):[/bold yellow]")
        for issue in report.issues[:10]:
            console.print(f"  * {issue}")
        if len(report.issues) > 10:
            console.print(f"  ... and {len(report.issues) - 10} more.")


@app.command("backtest")
def run_backtest(
    fixture_path: Path = typer.Option(
        Path("tests/fixtures/sample_market.jsonl"),
        "--fixture",
        "-f",
        help="Path to historical fixture JSONL file",
    ),
    initial_cash: float = typer.Option(1000.0, "--cash", help="Initial starting cash in USD"),
    strategy_name: str = typer.Option("baseline", "--strategy", "-s", help="Strategy: baseline"),
) -> None:
    """Run event-driven backtest of a strategy over historical fixture data."""
    if not fixture_path.exists():
        console.print(f"[bold red][ERROR] Fixture file does not exist:[/bold red] {fixture_path}")
        raise typer.Exit(code=1)

    events = list(read_fixture_jsonl(fixture_path))
    if not events:
        console.print("[bold red][ERROR] Fixture contains zero events.[/bold red]")
        raise typer.Exit(code=1)

    inst = Instrument(
        instrument_id="BTC-USDT",
        venue="paper",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="BTC",
        quote_asset="USDT",
        tick_size=0.01,
        lot_size=0.0001,
        min_notional=10.0,
        maker_fee_rate=0.001,
        taker_fee_rate=0.001,
    )

    strategy: BaseStrategy
    if strategy_name == "baseline":
        strategy = BaselineMomentumStrategy()
    else:
        console.print(f"[bold red][ERROR] Unknown strategy:[/bold red] {strategy_name}")
        raise typer.Exit(code=1)
    engine = BacktestEngine(instrument=inst, strategy=strategy, initial_cash=initial_cash)

    summary = engine.run(events)

    table = Table(title="Historical Backtest Results (Net of Costs)")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="bold")

    pnl_color = "green" if summary.net_pnl >= 0 else "red"
    table.add_row("Initial Cash", f"${summary.initial_cash:.2f}")
    table.add_row("Ending Cash", f"${summary.ending_cash:.2f}")
    table.add_row("Total Trades", str(summary.total_trades))
    table.add_row("Winning Trades", str(summary.winning_trades))
    table.add_row("Losing Trades", str(summary.losing_trades))
    table.add_row("Win Rate", f"{summary.win_rate:.1f}%")
    table.add_row("Gross PnL", f"${summary.gross_pnl:.2f}")
    table.add_row("Total Fees", f"${summary.total_fees:.2f}")
    table.add_row("Net Realized PnL", f"[{pnl_color}]${summary.net_pnl:.2f}[/{pnl_color}]")
    table.add_row("Total Traded Volume", f"${summary.total_volume_traded:.2f}")

    console.print(table)


@app.command("run")
def run_service(
    mode: str = typer.Option("paper", "--mode", "-m", help="Trading mode: paper or simulation"),
    config_path: Path = typer.Option(
        Path("config/paper.yaml"), "--config", "-c", help="Config YAML path"
    ),
    port: int = typer.Option(8000, "--port", "-p", help="Server port"),
) -> None:
    """Run paper trading platform and launch web GUI cockpit."""
    import uvicorn

    from trading_platform.api.server import app as fastapi_app

    cfg = load_config(config_path)
    console.print(
        f"[bold green][OK][/bold green] Starting Trading Platform in "
        f"[bold cyan]{mode.upper()}[/bold cyan] mode..."
    )
    console.print(f"  * Environment: [cyan]{cfg.app.environment}[/cyan]")
    console.print(f"  * Live Enabled: [cyan]{cfg.execution.live_enabled}[/cyan]")
    console.print(f"  * Web GUI Cockpit: [bold green]http://127.0.0.1:{port}/[/bold green]")
    console.print(f"  * API Docs: [bold green]http://127.0.0.1:{port}/docs[/bold green]\n")

    uvicorn.run(fastapi_app, host="127.0.0.1", port=port, log_level="info")


@risk_app.command("kill-switch")
def manage_kill_switch(
    enable: bool = typer.Option(
        False, "--enable", help="Activate persistent kill switch to stop all entries"
    ),
    disable: bool = typer.Option(
        False, "--disable", help="Deactivate kill switch to resume operations"
    ),
    reason: str = typer.Option(
        "Operator CLI command", "--reason", "-r", help="Reason for activation"
    ),
) -> None:
    """Inspect or toggle global persistent kill switch."""
    ks = KillSwitch()
    if enable:
        ks.activate(reason=reason)
        console.print(f"[bold red][HALTED][/bold red] Kill switch ACTIVATED: {reason}")
    elif disable:
        ks.deactivate()
        console.print("[bold green][RESUMED][/bold green] Kill switch DEACTIVATED.")
    else:
        active = ks.is_active()
        status_str = (
            "[bold red]ACTIVE[/bold red]" if active else "[bold green]INACTIVE[/bold green]"
        )
        console.print(f"Kill switch status: {status_str}")
        if active:
            console.print(f"Reason: {ks.get_reason()}")


if __name__ == "__main__":
    app()
