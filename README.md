# h10ecg

Records raw ECG packets from a Polar H10 chest strap over Bluetooth Low Energy, decodes them
byte by byte, measures how reliable the link is, and detects heartbeats. Detected beats are
checked against the strap's own beat-to-beat timing.

## Status

Work in progress. Recording works; the analysis functions in `my_code.py` are being written.

- [x] Record raw packets on a laptop or an iPhone
- [ ] Decode ECG packets (24-bit signed little-endian samples, in microvolts)
- [ ] Decode heart rate and beat-to-beat (RR) packets
- [ ] Measure sample rate, lost samples and arrival jitter
- [ ] Detect heartbeats (R peaks)
- [ ] Refine beat timing to better than one sample

## Setup

    python3 -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt

## Usage

    python record.py --minutes 5                # record from the strap
    python sim.py                               # or make a simulated recording
    python analyze.py recordings/<file>.jsonl   # print a report and save a chart
    python -m pytest                            # run the tests

`analyze.py` and the tests need the functions in `my_code.py`, so they fail until those are done.

## Files

| Path | Purpose |
|---|---|
| `my_code.py` | Packet decoding, link measurements and heartbeat detection |
| `record.py` | Records the strap from a laptop and reconnects if the link drops |
| `iphone-recorder/` | iPhone app that records the same format without a laptop nearby |
| `sim.py` | Generates a recording with known beats and known packet loss |
| `analyze.py` | Runs the analysis on a recording and saves a chart |
| `test_my_code.py` | Tests for `my_code.py` |

To install the iPhone app, open `iphone-recorder/H10Recorder.xcodeproj` in Xcode, choose a team
and bundle identifier under Signing & Capabilities, and run it on a device.

## Recording format

One JSON object per line, one line per Bluetooth packet or connection event:

    {"t": 31895.043, "ch": "ecg", "hex": "00..."}

`t` is the receiving device's clock in seconds, `ch` is `ecg`, `hr`, `connected` or
`disconnected`, and `hex` is the untouched packet. Raw packets are kept so that a recording can
be decoded again whenever the decoder changes.

## AI use

Claude wrote the iPhone app and the starter files (recorder, simulator, report and tests).
I am writing `my_code.py`.

Not a medical device. Do not use the output to judge anyone's health.
