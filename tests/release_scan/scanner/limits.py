"""How long the scan waits for each thing it waits for.

One object holds every limit. scan.main() takes it and hands it down to the process that observes an attempt, so a test
gives limits of a second and replaces no code.
"""

from __future__ import annotations

import dataclasses
import json


@dataclasses.dataclass(frozen=True)
class Limits:
    """Seconds, each for one wait. Whatever is left of the budget of the run cuts every one of them short."""

    start: float = 420  # for EDT to answer on /health
    own: float = 10  # for the line the server was asked to write to show in the log of the workspace
    ready: float = 420  # for an imported project to read ready
    settle: float = 240  # for the background checks of the fixture to stop
    call: float = 180  # one HTTP exchange may be silent
    building: float = 120  # the harness repeats a call refused because the project is building
    stall: float = 510  # the observer may write nothing: a call, its repeats and the background job it became
    free: float = 60  # for the folder and the port of the attempt before to become free
    install: float = 1200  # one run of the p2 director
    budget: float = 4200  # all the attempts of a run
    pause: float = 2  # between two looks at what is waited for

    def told(self) -> str:
        """The limits as one argument of a command line."""
        return json.dumps(dataclasses.asdict(self), separators=(",", ":"))

    @classmethod
    def read(cls, text: str) -> "Limits":
        return cls(**json.loads(text))
