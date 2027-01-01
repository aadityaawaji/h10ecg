"""Record raw Bluetooth packets from a Polar H10 to a .jsonl file.

Packets are saved exactly as they arrive, so you can change your decoder later
without recording again. If the link drops, this reconnects and carries on.
"""
import argparse
import asyncio
import json
import time
from datetime import datetime
from pathlib import Path

from bleak import BleakClient, BleakScanner

HEART_RATE = "00002a37-0000-1000-8000-00805f9b34fb"   # standard Bluetooth heart rate
PMD_CONTROL = "fb005c81-02e7-f387-1cad-8acd2d8df0c8"  # Polar: commands go here
PMD_DATA = "fb005c82-02e7-f387-1cad-8acd2d8df0c8"     # Polar: ECG packets come from here

# start, ECG, [sample rate: 1 value, 130 Hz], [resolution: 1 value, 14 bits]
START_ECG = bytes([0x02, 0x00, 0x00, 0x01, 0x82, 0x00, 0x01, 0x01, 0x0E, 0x00])
STOP_ECG = bytes([0x03, 0x00])


class Recorder:
    def __init__(self, path):
        self.file = open(path, "w")
        self.ecg_packets = 0
        self.stopped_cleanly = True

    def save(self, channel, data=b""):
        row = {"t": time.perf_counter(), "ch": channel, "hex": bytes(data).hex()}
        self.file.write(json.dumps(row) + "\n")
        if channel == "ecg":
            self.ecg_packets += 1

    async def session(self, device, deadline):
        """One connection. Returns when time is up or the link drops."""
        lost = asyncio.Event()
        replies = asyncio.Queue()

        async def command(data):
            while not replies.empty():
                replies.get_nowait()
            await client.write_gatt_char(PMD_CONTROL, data, response=True)
            while True:
                reply = await asyncio.wait_for(replies.get(), 10)
                # reply: 0xF0, the command, the measurement type, status (0 = OK)
                if len(reply) >= 4 and reply[0] == 0xF0 and reply[1] == data[0]:
                    return reply[3]

        async with BleakClient(device, disconnected_callback=lambda _: lost.set()) as client:
            self.save("connected")
            await client.start_notify(PMD_CONTROL, lambda _, d: replies.put_nowait(bytes(d)))
            await client.start_notify(PMD_DATA, lambda _, d: self.save("ecg", d))
            await client.start_notify(HEART_RATE, lambda _, d: self.save("hr", d))
            await command(STOP_ECG)   # clear any stream left over; an error here is fine
            status = await command(START_ECG)
            if status != 0:
                raise RuntimeError(f"The strap refused to start ECG (status {status})")
            self.stopped_cleanly = False
            print("Recording. Press Ctrl+C to stop early.")
            try:
                while time.perf_counter() < deadline and not lost.is_set():
                    try:
                        await asyncio.wait_for(lost.wait(), 5)
                    except asyncio.TimeoutError:
                        left = max(0, deadline - time.perf_counter())
                        print(f"  {self.ecg_packets} ECG packets, {left:.0f} s left")
            finally:
                # Polar warns that the H10 stays on and drains its battery
                # if the app never stops the stream.
                if not lost.is_set():
                    self.stopped_cleanly = await command(STOP_ECG) == 0
                    print("ECG stream stopped." if self.stopped_cleanly else "The strap did not confirm the stop.")
        if lost.is_set() and not self.stopped_cleanly:
            self.save("disconnected")
            print("Link lost. Trying to reconnect...")


async def main(minutes):
    folder = Path("recordings")
    folder.mkdir(exist_ok=True)
    path = folder / f"{datetime.now():%Y-%m-%d_%H-%M-%S}.jsonl"
    recorder = Recorder(path)
    deadline = None
    failures = 0
    try:
        while deadline is None or time.perf_counter() < deadline:
            print("Looking for the strap...")
            try:
                device = await BleakScanner.find_device_by_filter(
                    lambda d, ad: (ad.local_name or d.name or "").startswith("Polar H10"), timeout=15)
                if device is None:
                    print("Not found. Wear it with wet electrodes, and close any Polar phone app.")
                    if deadline is None:
                        return
                    continue
                if deadline is None:
                    deadline = time.perf_counter() + minutes * 60
                await recorder.session(device, deadline)
                failures = 0
            except Exception as error:   # a dropped link can surface as many error types
                failures += 1
                print(f"Problem: {type(error).__name__}: {error}")
                if failures >= 5:
                    print("Giving up after 5 failures in a row.")
                    return
                await asyncio.sleep(1)
    finally:
        recorder.file.close()
        print(f"Saved {path} ({recorder.ecg_packets} ECG packets)")
        if not recorder.stopped_cleanly:
            print("The stream was NOT stopped cleanly. Run `python record.py --minutes 0.1` near "
                  "the strap before you take it off, or its battery may drain.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--minutes", type=float, default=5)
    try:
        asyncio.run(main(parser.parse_args().minutes))
    except KeyboardInterrupt:
        pass
