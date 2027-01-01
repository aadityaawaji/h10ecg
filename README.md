# H10 link lab

Records raw ECG packets from a Polar H10 over Bluetooth Low Energy, decodes them,
measures how reliable the link is, and checks a heartbeat detector against the
strap's own beat timing.

    python sim.py                        # make a fake recording, no strap needed
    python -m pytest -x                  # check my_code.py, stopping at the first failure
    python record.py --minutes 5         # record from the real strap
    python analyze.py recordings/X.jsonl # print the report and save a chart

| File | Who writes it |
|---|---|
| `my_code.py` | You. Five functions, in order. |
| `record.py`, `sim.py`, `analyze.py`, `test_my_code.py` | Provided starter code. Read them; you should be able to explain `record.py`. |

## iPhone recorder

`iphone-recorder/` is a small iPhone app that records the strap without a laptop nearby. It
saves the same `.jsonl` format as `record.py`. To install it, open
`iphone-recorder/H10Recorder.xcodeproj` in Xcode, choose your own team and bundle identifier
under Signing & Capabilities, then run it on your iPhone.

## What was written with AI

Claude wrote the iPhone recorder and the starter files. I'm writing `my_code.py`: the packet
decoding, the link measurements and the heartbeat detection.

Not a medical device. Don't use the output to judge your health.
