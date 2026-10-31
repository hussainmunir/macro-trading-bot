"""Persistent file/state-backed Kill Switch."""

from pathlib import Path


class KillSwitch:
    """Persistent Kill Switch that halts all trading across restarts."""

    def __init__(self, state_file: Path | str = "kill_switch.active") -> None:
        self.state_file = Path(state_file)

    def is_active(self) -> bool:
        """Return True if kill switch is currently engaged."""
        return self.state_file.exists()

    def activate(self, reason: str = "Operator manual kill switch") -> None:
        """Engage kill switch and record reason."""
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        with open(self.state_file, "w", encoding="utf-8") as f:
            f.write(f"ACTIVATED: {reason}\n")

    def deactivate(self) -> None:
        """Release kill switch."""
        if self.state_file.exists():
            self.state_file.unlink()

    def get_reason(self) -> str | None:
        """Get the reason why kill switch was activated, if active."""
        if self.is_active():
            try:
                return self.state_file.read_text(encoding="utf-8").strip()
            except Exception:
                return "Active (could not read reason)"
        return None
