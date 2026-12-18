"""Figures and the night report."""

from __future__ import annotations

import base64
import io
import json
from datetime import datetime, timezone
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LogNorm, ListedColormap
from matplotlib.patches import Patch

from . import cpc

STAGE_COLOURS = {
    cpc.UNSCORED: "#37474F",
    cpc.STABLE: "#2E7D32",
    cpc.UNSTABLE: "#EF6C00",
    cpc.REM_WAKE: "#1565C0",
}


def _strip(ax, x: np.ndarray, values: np.ndarray, cmap, vmin, vmax) -> None:
    """Draw a one-row categorical band across the time axis."""
    if x.size == 0:
        return
    ax.imshow(values[None, :], aspect="auto", cmap=cmap, vmin=vmin, vmax=vmax,
              extent=(float(x[0]), float(x[-1]), 0.0, 1.0),
              interpolation="nearest")
    ax.set_ylim(0, 1)


def _hours(t_s: np.ndarray, start_wall_ms: int) -> np.ndarray:
    """Clock hours since the recording began, for readable axes."""
    return t_s / 3600.0


GOOGLE_COLOURS = {
    "AWAKE": "#C62828", "RESTLESS": "#EF6C00", "LIGHT": "#64B5F6",
    "ASLEEP": "#1565C0", "DEEP": "#1A237E", "REM": "#7B1FA2",
}


def figure(res: cpc.CpcResult, spo2, period, events, start_wall_ms: int,
           out_png: Path, google_track=None) -> Path:
    """Stacked panels sharing one time axis."""
    n_panels = 5 if google_track is not None else 4
    ratios = [3, 0.6, 1.6, 1.2] if google_track is None else [3, 0.6, 0.6, 1.6, 1.2]
    fig, axes = plt.subplots(
        n_panels, 1, figsize=(12, 9 if n_panels == 4 else 10), sharex=True,
        gridspec_kw={"height_ratios": ratios, "hspace": 0.12},
    )
    axes = list(axes)
    fig.patch.set_facecolor("#FAFAFA")

    # Panel 1, the sleep spectrogram.
    ax = axes[0]
    if res.coupling.size and res.freq.size:
        band = res.freq <= 0.5
        z = res.coupling[:, band].T
        floor = np.percentile(z[z > 0], 5) if (z > 0).any() else 1e-6
        z = np.maximum(z, floor)
        ax.pcolormesh(
            _hours(res.t, start_wall_ms), res.freq[band], z,
            norm=LogNorm(vmin=floor, vmax=z.max()), cmap="magma", shading="auto",
        )
        for y in (0.01, 0.1, 0.4):
            ax.axhline(y, color="#FFFFFF", lw=0.6, ls="--", alpha=0.5)
        ax.text(0.002, 0.25, "HFC", transform=ax.get_yaxis_transform(),
                color="w", fontsize=8, va="center")
        ax.text(0.002, 0.05, "LFC", transform=ax.get_yaxis_transform(),
                color="w", fontsize=8, va="center")
    ax.set_ylabel("coupling frequency (Hz)")
    ax.set_title("Cardiopulmonary coupling spectrogram", loc="left", fontsize=11)

    # Panel 2, the staged band. Drawn with imshow rather than pcolormesh: a
    # one-row mesh has no height to give a quadrilateral and comes out blank.
    ax = axes[1]
    if res.stage.size:
        order = [cpc.UNSCORED, cpc.STABLE, cpc.UNSTABLE, cpc.REM_WAKE]
        lut = ListedColormap([STAGE_COLOURS[s] for s in order])
        remap = np.zeros(res.stage.size)
        for i, s in enumerate(order):
            remap[res.stage == s] = i
        _strip(ax, _hours(res.t, start_wall_ms), remap, lut, 0, 3)
    ax.set_yticks([])
    ax.set_ylabel("stage", rotation=0, ha="right", va="center")

    # Optional panel, Google's own staging for comparison.
    if google_track is not None:
        ax = axes.pop(2)
        from .takeout import STAGE_ORDER
        lut = ListedColormap(["#ECEFF1"] + [GOOGLE_COLOURS[s] for s in STAGE_ORDER])
        _strip(ax, _hours(res.t, start_wall_ms),
               np.asarray(google_track) + 1, lut, 0, len(STAGE_ORDER))
        ax.set_yticks([])
        ax.set_ylabel("Google", rotation=0, ha="right", va="center")

    # Panel 3, saturation.
    ax = axes[2]
    if spo2 is not None and spo2.t.size:
        ax.plot(_hours(spo2.t, start_wall_ms), spo2.spo2, lw=0.8, color="#0277BD")
        for ev in events:
            ax.axvspan(ev.start_s / 3600.0, ev.end_s / 3600.0,
                       color="#C62828", alpha=0.18, lw=0)
        ax.axhline(90, color="#C62828", lw=0.6, ls="--")
        finite = spo2.spo2[np.isfinite(spo2.spo2)]
        if finite.size:
            ax.set_ylim(max(60, finite.min() - 3), 100.5)
    ax.set_ylabel("SpO2 (%)")

    # Panel 4, movement.
    ax = axes[3]
    if period is not None and period.epochs_t.size:
        ax.fill_between(_hours(period.epochs_t, start_wall_ms),
                        (~period.asleep).astype(float),
                        step="mid", color="#455A64", alpha=0.7, lw=0)
        ax.axvline(period.onset_s / 3600.0, color="#2E7D32", lw=1.2)
        ax.axvline(period.conclusion_s / 3600.0, color="#2E7D32", lw=1.2)
    ax.set_yticks([])
    ax.set_ylabel("wake", rotation=0, ha="right", va="center")
    ax.set_xlabel("hours since recording started")

    handles = [Patch(facecolor=STAGE_COLOURS[k], label=cpc.LABELS[k])
               for k in (cpc.STABLE, cpc.UNSTABLE, cpc.REM_WAKE, cpc.UNSCORED)]
    if google_track is not None:
        from .takeout import STAGE_ORDER
        present = sorted({int(v) for v in np.asarray(google_track) if v >= 0})
        handles += [Patch(facecolor=GOOGLE_COLOURS[STAGE_ORDER[i]],
                          label=f"Google {STAGE_ORDER[i].lower()}") for i in present]
    fig.legend(handles=handles, loc="lower center", ncol=min(len(handles), 6),
               frameon=False, fontsize=8, bbox_to_anchor=(0.5, -0.02))

    fig.savefig(out_png, dpi=130, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    return out_png


HOW_TO_READ = """
The spectrogram is the primary panel. Time runs left to right across the night.
The vertical axis is not a breathing rate or a heart rate; it is the frequency
at which heart period and breathing effort vary together. Bright regions are
where the two signals are strongly coupled at that frequency.

Reading it comes down to vertical position. A bright band high in the panel,
above 0.1 Hz, is high frequency coupling: heart period and breathing moving
together once every two to ten seconds, which is what stable non-REM sleep
looks like. A bright band low in the panel, between 0.01 and 0.1 Hz, is low
frequency coupling, a slow cyclic variation that accompanies unstable sleep.
Brightness confined to the bottom of the panel corresponds to REM and wake.

The narrow case matters most for breathing. When the low frequency band
concentrates into a thin bright line rather than a diffuse smear, the cycle
length is repeating with little variation, which is the signature of periodic
breathing. That is reported separately as narrow band elevated low frequency
coupling. A diffuse low frequency smear points at fragmentation from some other
cause.

The stage strip below restates the dominant band per window as a colour: green
stable non-REM, orange unstable non-REM, blue REM or wake, grey unscored. Grey
is not a gap in the night, it is a window where movement or signal quality made
the coupling estimate untrustworthy.

Where a Google Health export is supplied, a second strip shows its staging for
the same night. That axis is not the same one: light, deep and REM describe EEG
depth, while stable and unstable describe how regularly heart period and
breathing move together. The two should agree closely on sleep against wake and
need not agree on depth.

The saturation panel plots SpO2 with detected desaturations shaded. The dashed
line sits at 90 percent. The bottom panel marks movement-derived wake, with the
two vertical lines at detected sleep onset and conclusion.
"""


def html_report(out_html: Path, png: Path, metrics: dict, session_meta: dict,
                notes: list[str], how_to_read: str | None = None,
                caveat: str | None = None) -> Path:
    img_b64 = base64.b64encode(png.read_bytes()).decode("ascii")

    def table(d: dict, title: str) -> str:
        rows = []
        for k, v in d.items():
            if isinstance(v, dict):
                v = ", ".join(f"{kk} {vv}" for kk, vv in v.items())
            label = k.replace("_", " ")
            rows.append(f"<tr><th>{label}</th><td>{v}</td></tr>")
        return (f"<h2>{title}</h2><table>" + "".join(rows) + "</table>")

    generated = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M %Z")
    note_html = "".join(f"<li>{n}</li>" for n in notes)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Sleep analysis {session_meta.get('session_id', '')}</title>
<style>
  body {{ font-family: -apple-system, Segoe UI, Roboto, sans-serif;
         max-width: 1100px; margin: 2rem auto; padding: 0 1.25rem;
         color: #1a1a1a; line-height: 1.55; }}
  h1 {{ font-size: 1.5rem; margin-bottom: 0.2rem; }}
  h2 {{ font-size: 1.1rem; margin-top: 2rem; border-bottom: 1px solid #ddd;
        padding-bottom: 0.3rem; }}
  .sub {{ color: #666; font-size: 0.9rem; margin-top: 0; }}
  table {{ border-collapse: collapse; width: 100%; margin-top: 0.5rem;
           font-size: 0.9rem; }}
  th {{ text-align: left; font-weight: 600; padding: 0.35rem 0.75rem 0.35rem 0;
        width: 18rem; vertical-align: top; color: #333; }}
  td {{ padding: 0.35rem 0; }}
  tr:nth-child(even) {{ background: #f7f7f7; }}
  img {{ width: 100%; margin-top: 1rem; border: 1px solid #ddd; }}
  .howto {{ white-space: pre-wrap; background: #f4f7f9; padding: 1rem 1.25rem;
            border-left: 3px solid #0277BD; font-size: 0.9rem; }}
  .caveat {{ background: #fff8e1; border-left: 3px solid #F9A825;
             padding: 0.75rem 1.25rem; font-size: 0.9rem; }}
  ul {{ font-size: 0.9rem; }}
</style>
</head>
<body>
<h1>Sleep analysis</h1>
<p class="sub">{session_meta.get('session_id', '')} &middot;
{session_meta.get('device_model', 'unknown device')} &middot;
generated {generated}</p>

<div class="caveat">
{caveat or ("Not a medical device and not a diagnostic result. Cardiopulmonary "
"coupling here is a reimplementation of the published method from raw wrist "
"PPG, not the cleared SleepImage system, and the indices are not "
"interchangeable with a sleep study or with SleepImage output. SpO2 is derived "
"from an undocumented sensor with coefficients that need calibrating against a "
"reference oximeter before any absolute value means anything.")}
</div>

<img src="data:image/png;base64,{img_b64}" alt="Sleep spectrogram, stage strip, saturation and movement panels">

<h2>How to read the figure</h2>
<div class="howto">{(how_to_read or HOW_TO_READ).strip()}</div>

{table(metrics.get('sleep', {}), 'Sleep period')}
{table(metrics['heart'], 'Heart rate and cycles') if metrics.get('heart') else ''}
{table(metrics['cpc'], 'Coupling') if metrics.get('cpc') else ''}
{table(metrics['oximetry'], 'Oximetry') if metrics.get('oximetry') else ''}
{table(metrics['google'], 'Google Health, same night') if metrics.get('google') else ''}
{table(metrics.get('signal', {}), 'Signal quality')}

<h2>Notes</h2>
<ul>{note_html}</ul>
</body>
</html>
"""
    out_html.write_text(html, encoding="utf-8")
    return out_html


def write_json(path: Path, metrics: dict) -> Path:
    path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return path


def figure_hr(res, period, start_wall_ms: int, out_png: Path,
              google_track=None) -> Path:
    """Heart-rate-only night: spectrogram, trace with surges, movement."""
    n = 4 if google_track is not None else 3
    ratios = [2.4, 2.0, 1.0] if google_track is None else [2.4, 0.6, 2.0, 1.0]
    fig, axes = plt.subplots(n, 1, figsize=(12, 8.5), sharex=True,
                             gridspec_kw={"height_ratios": ratios, "hspace": 0.12})
    axes = list(axes)
    fig.patch.set_facecolor("#FAFAFA")

    ax = axes[0]
    if res.spec_p.size:
        band = (res.spec_f > 0) & (res.spec_f <= 0.1)
        z = res.spec_p[:, band].T
        finite = z[np.isfinite(z) & (z > 0)]
        if finite.size:
            floor = np.percentile(finite, 5)
            z = np.where(np.isfinite(z), np.maximum(z, floor), floor)
            ax.pcolormesh(res.spec_t / 3600.0, res.spec_f[band], z,
                          norm=LogNorm(vmin=floor, vmax=z.max()), cmap="magma",
                          shading="auto")
        for y in (1 / 120, 1 / 25):
            ax.axhline(y, color="#FFFFFF", lw=0.6, ls="--", alpha=0.6)
        ax.text(0.99, 0.024, "apnoea-cycle band", transform=ax.get_yaxis_transform(),
                color="w", fontsize=8, va="center", ha="right")
    ax.set_ylabel("cycle frequency (Hz)")
    ax.set_title("Heart-rate variation spectrogram", loc="left", fontsize=11)

    if google_track is not None:
        ax = axes.pop(1)
        from .takeout import STAGE_ORDER
        lut = ListedColormap(["#ECEFF1"] + [GOOGLE_COLOURS[s] for s in STAGE_ORDER])
        if res.spec_t.size:
            _strip(ax, res.spec_t / 3600.0, np.asarray(google_track) + 1, lut, 0,
                   len(STAGE_ORDER))
        ax.set_yticks([])
        ax.set_ylabel("Google", rotation=0, ha="right", va="center")

    ax = axes[1]
    if res.grid_t.size:
        ax.plot(res.grid_t / 3600.0, res.hr, lw=0.6, color="#455A64")
        cyc = [s for s in res.surges if s.cyclic]
        other = [s for s in res.surges if not s.cyclic]
        if other:
            ax.scatter([s.peak_s / 3600.0 for s in other],
                       [np.interp(s.peak_s, res.grid_t, res.hr) for s in other],
                       s=8, color="#90A4AE", zorder=3, label="isolated surge")
        if cyc:
            ax.scatter([s.peak_s / 3600.0 for s in cyc],
                       [np.interp(s.peak_s, res.grid_t, res.hr) for s in cyc],
                       s=10, color="#C62828", zorder=4, label="cyclic surge")
        ax.legend(loc="upper right", fontsize=8, frameon=False)
    ax.set_ylabel("heart rate (bpm)")

    ax = axes[2]
    if period is not None and period.epochs_t.size:
        ax.fill_between(period.epochs_t / 3600.0, (~period.asleep).astype(float),
                        step="mid", color="#455A64", alpha=0.7, lw=0)
        ax.axvline(period.onset_s / 3600.0, color="#2E7D32", lw=1.2)
        ax.axvline(period.conclusion_s / 3600.0, color="#2E7D32", lw=1.2)
    ax.set_yticks([])
    ax.set_ylabel("wake", rotation=0, ha="right", va="center")
    ax.set_xlabel("hours since recording started")

    fig.savefig(out_png, dpi=130, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    return out_png


HOW_TO_READ_HR = """
This night was recorded from heart rate and movement only. The Pixel Watch's
raw optical sensor is reserved for Google's own apps on this firmware, so there
is no oxygen trace and no breath-by-breath signal here.

The top panel is a spectrogram of heart rate. Time runs left to right. The
vertical axis is how fast heart rate is rising and falling, not the heart rate
itself. Brightness between the two dashed lines, cycles of 25 to 120 seconds,
is the pattern repeated breathing pauses leave: heart rate drifts down during a
pause and jumps up at the arousal that ends it. A bright band there that lasts
many minutes is the thing to look at. Brightness near the bottom is slow drift.

The middle panel is the heart-rate trace. Red dots are surges that occurred in
runs of three or more at apnoea-like spacing; grey dots are isolated surges,
usually movement or a single arousal. The cyclic-variation index counts the red
dots per hour of sleep.

The bottom panel marks movement-derived wake, with the vertical lines at sleep
onset and conclusion.

This is a screen, not a measurement of breathing. It tends to catch moderate
and severe patterns and miss mild ones, and any event that does not move heart
rate is invisible to it. For oxygen and breathing events the SleepImage ring is
the instrument to trust.
"""
