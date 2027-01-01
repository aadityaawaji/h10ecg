"""Make a fake recording in the same format as record.py, with known answers."""
import json
from pathlib import Path

import numpy as np

TRUE_RATE = 129.4      # deliberately not 130: the real strap isn't exact either
PER_PACKET = 73
START_NS = 599616000000000000   # where an H10's clock starts if nobody sets it


def simulate(seconds=180, drop=(100, 101, 102), noise_uv=25, seed=1):
    """Return (rows, truth). `drop` lists the ECG packets that go missing."""
    rng = np.random.default_rng(seed)
    # Beat times: about 72 bpm, speeding up and slowing down with breathing.
    beats, t = [], 0.6
    while t < seconds - 0.5:
        beats.append(t)
        t += 0.83 + 0.05 * np.sin(2 * np.pi * t / 4.5) + rng.normal(0, 0.012)
    beats = np.array(beats)

    time = np.arange(int(seconds * TRUE_RATE)) / TRUE_RATE
    ecg = 150 * np.sin(2 * np.pi * 0.25 * time) + rng.normal(0, noise_uv, len(time))
    for delay, height, width in [(-0.16, 90, 0.022), (-0.03, -110, 0.009), (0, 1100, 0.011),
                                 (0.03, -230, 0.010), (0.25, 260, 0.045)]:
        for b in beats:
            near = np.abs(time - b - delay) < 6 * width
            ecg[near] += height * np.exp(-0.5 * ((time[near] - b - delay) / width) ** 2)
    ecg = np.round(ecg).astype(int)

    rows = []
    for k in range(len(ecg) // PER_PACKET):
        if k in drop:
            continue
        chunk = ecg[k * PER_PACKET:(k + 1) * PER_PACKET]
        last = ((k + 1) * PER_PACKET - 1) / TRUE_RATE
        raw = (bytes([0]) + (START_NS + int(last * 1e9)).to_bytes(8, "little") + bytes([0])
               + b"".join(int(s).to_bytes(3, "little", signed=True) for s in chunk))
        rows.append({"t": last + 0.05 + rng.exponential(0.008), "ch": "ecg", "hex": raw.hex()})

    sent = 1
    for sec in range(1, int(seconds)):
        done = int(np.searchsorted(beats, sec - 0.2))
        rr = np.round(np.diff(beats)[sent - 1:max(done - 1, sent - 1)] * 1024).astype(int)
        sent = max(done, sent)
        raw = bytes([0x10 if len(rr) else 0, 72]) + b"".join(int(r).to_bytes(2, "little") for r in rr)
        rows.append({"t": sec + 0.05, "ch": "hr", "hex": raw.hex()})
    rows.sort(key=lambda r: r["t"])
    return rows, {"beats_s": beats, "ecg": ecg, "rate": TRUE_RATE,
                  "lost_samples": len(drop) * PER_PACKET}


if __name__ == "__main__":
    out = Path("recordings/sim.jsonl")
    out.parent.mkdir(exist_ok=True)
    rows, truth = simulate()
    out.write_text("".join(json.dumps(r) + "\n" for r in rows))
    print(f"Wrote {out}: {len(truth['beats_s'])} true beats, "
          f"{truth['lost_samples']} samples dropped on purpose, true rate {TRUE_RATE} Hz")
