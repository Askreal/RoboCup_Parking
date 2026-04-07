import time

class DockingStopwatch:
    """Stopwatch for measuring time between docking start and completion."""

    def __init__(self, logger=None):
        self._start_time: float | None = None
        self._elapsed: float = 0.0
        self._sessions: list[float] = []   # history of all completed sessions
        self._logger = logger

    # ── Core controls ───────────────────────────────────────────────────────

    def start(self) -> None:
        """Call when docking is enabled (is_enabled = True)."""
        self._start_time = time.monotonic()
        self._elapsed = 0.0
        if self._logger:
            self._logger.info('⏱️  Stopwatch STARTED')

    def stop(self) -> float:
        """Call when docking completes. Returns elapsed seconds."""
        if self._start_time is None:
            return 0.0
        self._elapsed = time.monotonic() - self._start_time
        self._sessions.append(self._elapsed)
        self._start_time = None
        if self._logger:
            self._logger.info(
                f'⏱️  Docking time: {self.format(self._elapsed)}'
                f'  |  Best: {self.format(self.best_time)}'
                f'  |  Avg: {self.format(self.average_time)}'
            )
        return self._elapsed

    def reset(self) -> None:
        """Hard reset — clears current run but keeps session history."""
        self._start_time = None
        self._elapsed = 0.0

    # ── Live query ──────────────────────────────────────────────────────────

    @property
    def elapsed(self) -> float:
        """Seconds elapsed so far (live if running, final if stopped)."""
        if self._start_time is not None:
            return time.monotonic() - self._start_time
        return self._elapsed

    @property
    def is_running(self) -> bool:
        return self._start_time is not None

    # ── Session stats ───────────────────────────────────────────────────────

    @property
    def last_time(self) -> float | None:
        return self._sessions[-1] if self._sessions else None

    @property
    def best_time(self) -> float | None:
        return min(self._sessions) if self._sessions else None

    @property
    def average_time(self) -> float | None:
        return sum(self._sessions) / len(self._sessions) if self._sessions else None

    @property
    def session_count(self) -> int:
        return len(self._sessions)

    # ── Utility ─────────────────────────────────────────────────────────────

    @staticmethod
    def format(seconds: float | None) -> str:
        """Format seconds as  MM:SS.s  (e.g. 01:23.4)"""
        if seconds is None:
            return '--:--.-'
        m = int(seconds // 60)
        s = seconds % 60
        return f'{m:02d}:{s:04.1f}'