"""Reading Google Takeout sleep exports.

The export covers the sleep domain only: sessions, 30-second stages and a
composite score. There is no oximetry in it, so it cannot be a source of
saturation, but it is a useful second opinion on when the night started and
ended and on how the stages fell.

Note that Google's axis is not the same as the coupling axis. Stable and
unstable NREM cut across light and deep, because coupling measures how
regularly heart period and breathing move together rather than EEG depth. A
stable NREM block usually overlaps deep sleep and a good part of light sleep,
so the two tracks agreeing on wake and disagreeing on depth is the expected
result, not a fault in either.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

# Both of Google's vocabularies. The stage algorithm emits the first set, the
# older restlessness algorithm the second.
STAGE_ORDER = ["AWAKE", "RESTLESS", "LIGHT", "ASLEEP", "DEEP", "REM"]
ASLEEP_STATES = {"LIGHT", "DEEP", "REM", "ASLEEP", "RESTLESS"}


@dataclass
class TakeoutSession:
    sleep_id: str
    sleep_type: str
    start: datetime
    end: datetime
    minutes_asleep: int
    minutes_awake: int
    algorithm_version: str
    score: dict | None = None
    stages: list = None

    @property
    def duration_min(self) -> float:
        return (self.end - self.start).total_seconds() / 60.0


def _parse_ts(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return [r for r in csv.DictReader(fh) if any(r.values())]


def load(directory: str | Path) -> list[TakeoutSession]:
    """Load every session found in a directory of Takeout CSVs."""
    d = Path(directory)
    sessions: dict[str, TakeoutSession] = {}

    for f in sorted(d.glob("*UserSleeps*.csv")):
        for r in _rows(f):
            sid = r["sleep_id"]
            sessions[sid] = TakeoutSession(
                sleep_id=sid,
                sleep_type=r.get("sleep_type", ""),
                start=_parse_ts(r["sleep_start"]),
                end=_parse_ts(r["sleep_end"]),
                minutes_asleep=int(r.get("minutes_asleep") or 0),
                minutes_awake=int(r.get("minutes_awake") or 0),
                algorithm_version=r.get("algorithm_version", ""),
                stages=[],
            )

    for f in sorted(d.glob("*UserSleepStages*.csv")):
        for r in _rows(f):
            s = sessions.get(r["sleep_id"])
            if s is None:
                continue
            s.stages.append((
                _parse_ts(r["sleep_stage_start"]),
                _parse_ts(r["sleep_stage_end"]),
                r["sleep_stage_type"],
            ))

    for f in sorted(d.glob("*UserSleepScores*.csv")):
        for r in _rows(f):
            s = sessions.get(r["sleep_id"])
            if s is None:
                continue
            def num(key):
                try:
                    v = float(r.get(key) or "nan")
                except ValueError:
                    return None
                return None if v < 0 else round(v, 1)
            s.score = {
                "overall_score": num("overall_score"),
                "duration_score": num("duration_score"),
                "composition_score": num("composition_score"),
                "revitalization_score": num("revitalization_score"),
                "deep_sleep_minutes": num("deep_sleep_minutes"),
                "rem_sleep_percent": num("rem_sleep_percent"),
                "resting_heart_rate": num("resting_heart_rate"),
                "restlessness_normalized": num("restlessness_normalized"),
            }

    for s in sessions.values():
        s.stages.sort(key=lambda x: x[0])
    return sorted(sessions.values(), key=lambda s: s.start)


def match(sessions: list[TakeoutSession], recording_start_ms: int,
          recording_duration_s: float, min_overlap_min: float = 20.0
          ) -> TakeoutSession | None:
    """Find the exported session that overlaps a recording from the watch app."""
    if not sessions or not recording_start_ms:
        return None
    r0 = datetime.fromtimestamp(recording_start_ms / 1000.0, tz=timezone.utc)
    r1 = datetime.fromtimestamp(
        (recording_start_ms / 1000.0) + recording_duration_s, tz=timezone.utc)

    best, best_overlap = None, 0.0
    for s in sessions:
        overlap = (min(r1, s.end) - max(r0, s.start)).total_seconds() / 60.0
        if overlap > best_overlap:
            best, best_overlap = s, overlap
    return best if best_overlap >= min_overlap_min else None


def stage_track(sess: TakeoutSession, recording_start_ms: int,
                grid_t: np.ndarray) -> np.ndarray:
    """Google's stage at each point on a recording-relative time grid.

    Returns indices into STAGE_ORDER, or -1 where the export has no stage.
    """
    out = np.full(grid_t.size, -1, dtype=int)
    if not sess.stages:
        return out
    base = recording_start_ms / 1000.0
    for start, end, kind in sess.stages:
        if kind not in STAGE_ORDER:
            continue
        s = start.timestamp() - base
        e = end.timestamp() - base
        out[(grid_t >= s) & (grid_t < e)] = STAGE_ORDER.index(kind)
    return out


def compare(track: np.ndarray, stage: np.ndarray, stable: int, unstable: int,
            rem_wake: int, unscored: int) -> dict:
    """How the coupling stages line up with Google's, where both have an opinion."""
    both = (track >= 0) & (stage != unscored)
    if not both.any():
        return {"compared_windows": 0}

    names = [STAGE_ORDER[i] for i in track[both]]
    ours = stage[both]
    asleep_google = np.array([n in ASLEEP_STATES for n in names])
    asleep_ours = ours != rem_wake

    agree_wake = float((asleep_google == asleep_ours).mean()) * 100.0

    deep_like = np.array([n in ("DEEP",) for n in names])
    out = {
        "compared_windows": int(both.sum()),
        "sleep_wake_agreement_pct": round(agree_wake, 1),
    }
    if deep_like.any():
        out["stable_during_google_deep_pct"] = round(
            100.0 * float((ours[deep_like] == stable).mean()), 1)
    rem_like = np.array([n == "REM" for n in names])
    if rem_like.any():
        out["rem_wake_during_google_rem_pct"] = round(
            100.0 * float((ours[rem_like] == rem_wake).mean()), 1)
    return out
