# h10ecg

Tools for recording raw ECG from a Polar H10 chest strap over Bluetooth Low Energy, measuring how reliable the wireless link is, and detecting heartbeats in the signal.

**Status: in progress.** Recording works on iPhone. The packet decoding, link measurement and heartbeat detection in `ecg_pipeline.py` are being written now.

## How it works

1. **Record.** The iPhone app or `record.py` subscribes to the strap's ECG and heart rate notifications and saves every raw packet with its arrival time. Both reconnect if the link drops.
2. **Decode.** Each ECG packet holds a 64-bit timestamp in nanoseconds and signed 24-bit little-endian samples in microvolts.
3. **Measure the link.** Strap timestamps are compared with sample counts and arrival times to find the true sample rate, lost samples, gaps and jitter.
4. **Detect heartbeats.** A band-pass filter and slope-based detector locates each beat, and the results are compared with the strap's own beat-to-beat intervals.

## Files

| Path | Purpose |
|---|---|
| `ecg_pipeline.py` | Packet decoding, link statistics and heartbeat detection |
| `iphone-recorder/` | SwiftUI app designed to keep recording with the screen locked |
| `record.py` | Recorder for a Mac or Windows laptop |
| `sim.py` | Generates a synthetic recording with known beats and known packet loss |
| `analyze.py` | Prints a report and saves a chart for a recording |
| `test_ecg_pipeline.py` | Tests for `ecg_pipeline.py` |

## Setup

Requires Python 3.10 or newer.

```
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m pytest
```

Tests for functions that aren't written yet fail with `NotImplementedError`.

To run the iPhone app, open `iphone-recorder/H10Recorder.xcodeproj` in Xcode and choose your own signing team and bundle identifier.

## Usage

Once `ecg_pipeline.py` is complete:

```
python sim.py
python analyze.py recordings/sim.jsonl
```

To record from a strap with a laptop, run `python record.py --minutes 5`. Stop the recording before taking the strap off, because the H10 can keep streaming and drain its battery.

## Limitations

- Agreement with the strap's own beat timing is not a measure of medical accuracy, because both use the same electrodes.
- The strap and the recorder use separate clocks, so this measures jitter, not one-way delay.
- This is not a medical device.

## Credits

The iPhone app, recorders, simulator, report script and tests were written with AI assistance (Claude). I am writing the decoding, link analysis and heartbeat detection in `ecg_pipeline.py`.
