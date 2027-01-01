"""Run the analysis on a recording, print the report and save a chart."""
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

import ecg_pipeline as pipeline


def load(path):
    rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
    ecg = [(r["t"], *pipeline.decode_ecg(bytes.fromhex(r["hex"]))) for r in rows if r["ch"] == "ecg"]
    hr = [(r["t"], *pipeline.decode_hr(bytes.fromhex(r["hex"]))) for r in rows if r["ch"] == "hr"]
    drops = sum(r["ch"] == "disconnected" for r in rows)
    return ecg, hr, drops


def longest_stretch(ecg, rate):
    """The longest run of packets with nothing missing."""
    runs = [[ecg[0]]]
    for before, now in zip(ecg, ecg[1:]):
        if (now[1] - before[1]) / 1e9 > 1.5 * len(now[2]) / rate:
            runs.append([])
        runs[-1].append(now)
    return max(runs, key=len)


def match_beats(my_times, hr, tolerance=0.06, chunk=30):
    """Compare my beats with the strap's RR values.

    The strap sends gaps between beats, not clock times, so add them up to get a
    train of beats, then slide each 30-beat chunk until it best fits pipeline. Small
    chunks stop clock drift from building up. Times are on the laptop's clock.
    """
    strap = [(t, rr / 1000) for t, _, rrs in hr for rr in rrs]
    strap = [s for s in strap if my_times[0] + 2 < s[0] < my_times[-1] - 2]
    errors, missed, total, used = [], 0, 0, set()
    for start in range(0, len(strap) - 9, chunk):
        part = strap[start:start + chunk]
        if len(part) < 10:
            break
        train = np.concatenate([[0], np.cumsum([rr for _, rr in part])])
        arrival = part[-1][0]
        # The last beat happened up to 3 s before its packet arrived.
        last = my_times[(my_times > arrival - 3.5) & (my_times < arrival + 0.5)]
        best = None
        for candidate in last:
            times = train + candidate - train[-1]
            nearest = np.abs(my_times[:, None] - times).argmin(axis=0)
            off = my_times[nearest] - times
            off -= np.median(off)
            score = (np.sum(np.abs(off) < tolerance), -np.median(np.abs(off)))
            if best is None or score > best[0]:
                best = (score, nearest, np.abs(off) < tolerance)
        if best is None:
            missed += len(part)
            total += len(part)
            continue
        _, nearest, ok = best
        total += len(part)
        missed += int(np.sum(~ok[1:]))
        used.update(nearest[ok].tolist())
        for i in range(len(part)):
            if ok[i] and ok[i + 1] and nearest[i + 1] == nearest[i] + 1:
                errors.append((my_times[nearest[i + 1]] - my_times[nearest[i]] - part[i][1]) * 1000)
    extra = (max(used) - min(used) + 1 - len(used)) if used else 0
    return np.array(errors), missed, extra, total


def main(path):
    ecg, hr, drops = load(path)
    if len(ecg) < 20:
        sys.exit("This recording is too short to analyze. Record at least a minute.")
    stats = pipeline.link_stats([(t, ts, len(s)) for t, ts, s in ecg])
    rate = stats["sample_rate_hz"]
    received = sum(len(s) for _, _, s in ecg)
    expected = received + stats["lost_samples"]

    print(f"\nLINK ({(ecg[-1][1] - ecg[0][1]) / 6e10:.1f} minutes)")
    print(f"  true sample rate     {rate:.2f} Hz (nominal 130)")
    print(f"  samples received     {received} of {expected} ({100 * received / expected:.2f}%)")
    print(f"  gaps                 {stats['gaps']}, longest {stats['longest_gap_s']:.1f} s")
    print(f"  disconnections       {drops}")
    print(f"  jitter, 95th pct     {stats['jitter_p95_ms']:.1f} ms")

    run = longest_stretch(ecg, rate)
    signal = np.concatenate([s for _, _, s in run]).astype(float)
    beats = pipeline.find_beats(signal, rate)
    print(f"\nBEATS (longest unbroken stretch, {len(signal) / rate:.0f} s)")
    print(f"  beats detected       {len(beats)}")
    if len(beats) < 15:
        print("  too few beats to compare; look at the chart")
    else:
        exact = pipeline.refine_peaks(signal, beats)
        # Laptop time of the first sample, from the packet that was least delayed.
        ends = np.cumsum([len(s) for _, _, s in run]) / rate
        origin = min(t - end for (t, _, _), end in zip(run, ends))
        for name, pos in (("whole samples", beats), ("refined", exact)):
            errors, missed, extra, total = match_beats(origin + pos / rate, hr)
            if len(errors) == 0:
                print("  could not line up with the strap's beats")
                break
            print(f"  {name:<20} typical (median) error {np.median(np.abs(errors)):.1f} ms, "
                  f"95th pct {np.percentile(np.abs(errors), 95):.1f} ms")
        else:
            print(f"  strap beats compared {total}, missed {missed}, extra {extra}")

    fig, (top, bottom) = plt.subplots(2, 1, figsize=(11, 6), layout="constrained")
    show = int(8 * rate)
    time = np.arange(len(signal)) / rate
    top.plot(time[:show], signal[:show], color="#2563eb", lw=1.2)
    first = beats[beats < show]
    top.plot(time[first], signal[first], "o", color="#dc2626", ms=6, label="detected beats")
    top.set(title="First 8 seconds of ECG", xlabel="seconds", ylabel="microvolts")
    fig.legend(loc="outside upper right", frameon=False)
    if len(beats) > 2:
        bottom.plot(time[beats[1:]], 60 * rate / np.diff(beats), color="#2563eb", lw=1.2)
    bottom.set(title="Heart rate from detected beats", xlabel="seconds", ylabel="beats per minute")
    for axis in (top, bottom):
        axis.spines[["top", "right"]].set_visible(False)
    out = Path(path).with_suffix(".png")
    fig.savefig(out, dpi=150)
    print(f"\nSaved {out}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python analyze.py recordings/<file>.jsonl")
    main(sys.argv[1])
