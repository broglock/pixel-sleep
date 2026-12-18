"""Loading a recording written by the watch app."""

from __future__ import annotations

import gzip
import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np


@dataclass
class Stream:
    """One sensor's samples. Times are seconds from the start of the session."""

    name: str
    t: np.ndarray
    values: np.ndarray  # shape (n_samples, n_channels)
    accuracy: np.ndarray
    header: str = ""

    @property
    def n_channels(self) -> int:
        return 0 if self.values.size == 0 else self.values.shape[1]

    @property
    def rate_hz(self) -> float:
        if self.t.size < 2:
            return 0.0
        dt = np.median(np.diff(self.t))
        return 0.0 if dt <= 0 else float(1.0 / dt)


@dataclass
class Session:
    path: Path
    meta: dict
    streams: dict = field(default_factory=dict)

    @property
    def start_wall_ms(self) -> int:
        return int(self.meta.get("start_wall_ms", 0))

    @property
    def duration_s(self) -> float:
        return float(self.meta.get("duration_s", 0.0))

    def stream(self, name: str) -> Stream | None:
        return self.streams.get(name)


def _read_csv_gz(path: Path, name: str) -> Stream:
    """Read ts_ns,accuracy,n,values rows into arrays."""
    times: list[int] = []
    acc: list[int] = []
    rows: list[list[float]] = []
    header = ""
    width = 0

    with gzip.open(path, "rt", encoding="ascii") as fh:
        for line in fh:
            if not line or line[0] == "#":
                header = line[1:].strip()
                continue
            if line.startswith("ts_ns"):
                continue
            parts = line.rstrip("\n").split(",", 3)
            if len(parts) < 4:
                continue
            try:
                ts = int(parts[0])
                a = int(parts[1])
                vals = [float(v) for v in parts[3].split(" ") if v]
            except ValueError:
                continue
            if not vals:
                continue
            width = max(width, len(vals))
            times.append(ts)
            acc.append(a)
            rows.append(vals)

    if not rows:
        return Stream(name, np.empty(0), np.empty((0, 0)), np.empty(0), header)

    # Rows are padded rather than dropped: a short frame still carries a valid
    # timestamp, and losing it would put a hole in the beat series.
    mat = np.full((len(rows), width), np.nan, dtype=np.float64)
    for i, r in enumerate(rows):
        mat[i, : len(r)] = r

    ts_ns = np.asarray(times, dtype=np.int64)
    t = (ts_ns - ts_ns[0]) / 1e9
    return Stream(name, t, mat, np.asarray(acc, dtype=np.int8), header)


def load(path: str | Path) -> Session:
    """Load a session directory written by the watch app."""
    p = Path(path)
    meta_file = p / "session.json"
    meta = json.loads(meta_file.read_text()) if meta_file.exists() else {}
    sess = Session(path=p, meta=meta)

    for name in ("ppg", "accel", "hr", "hrx"):
        f = p / f"{name}.csv.gz"
        if f.exists():
            sess.streams[name] = _read_csv_gz(f, name)

    # Align every stream to the earliest timestamp so they share a clock.
    bases = [s.t[0] for s in sess.streams.values() if s.t.size]
    if bases:
        # Each stream was already zeroed on its own first sample, so recover the
        # raw nanosecond origin to realign them against each other.
        raw = {}
        for name, s in sess.streams.items():
            f = p / f"{name}.csv.gz"
            with gzip.open(f, "rt", encoding="ascii") as fh:
                for line in fh:
                    if line and line[0] != "#" and not line.startswith("ts_ns"):
                        raw[name] = int(line.split(",", 1)[0])
                        break
        if raw:
            origin = min(raw.values())
            for name, s in sess.streams.items():
                if name in raw:
                    s.t = s.t + (raw[name] - origin) / 1e9

    return sess


def describe(sess: Session) -> str:
    lines = [
        f"session   {sess.meta.get('session_id', sess.path.name)}",
        f"device    {sess.meta.get('device_model', '?')} "
        f"(SDK {sess.meta.get('android_sdk', '?')})",
        f"duration  {sess.duration_s / 3600:.2f} h",
    ]
    for name, s in sess.streams.items():
        lines.append(
            f"  {name:<6} {s.values.shape[0]:>9} samples  "
            f"{s.n_channels:>2} ch  {s.rate_hz:6.1f} Hz"
        )
    return "\n".join(lines)
