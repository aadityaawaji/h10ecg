"""Tests for ecg_pipeline.py."""
import numpy as np
import pytest

import ecg_pipeline as pipeline
from sim import simulate


def test_1_decode_ecg():
    packet = bytes([0]) + (123456789).to_bytes(8, "little") + bytes([0])
    packet += bytes([0x01, 0x00, 0x00, 0xFF, 0xFF, 0xFF, 0xE8, 0x03, 0x00])
    timestamp, samples = pipeline.decode_ecg(packet)
    assert timestamp == 123456789
    assert list(samples) == [1, -1, 1000]
    for bad in (bytes([2]) + packet[1:], packet[:9] + bytes([1]) + packet[10:], packet[:-1]):
        with pytest.raises(ValueError):
            pipeline.decode_ecg(bad)


def test_2_decode_hr():
    bpm, rr = pipeline.decode_hr(bytes([0x10, 60, 0x00, 0x04, 0x00, 0x02]))
    assert bpm == 60 and list(rr) == pytest.approx([1000, 500])
    bpm, rr = pipeline.decode_hr(bytes([0x00, 75]))
    assert bpm == 75 and list(rr) == []
    bpm, rr = pipeline.decode_hr(bytes([0x19, 0x2C, 0x01, 0xAA, 0xBB, 0x00, 0x04]))
    assert bpm == 300 and list(rr) == pytest.approx([1000])


def test_3_link_stats():
    step = 73 / 129.4
    packets = [(100 + k * step + (0.02 if k % 10 == 0 else 0), 599616000000000000 + int(k * step * 1e9), 73)
               for k in range(200) if k not in (50, 51, 120)]
    s = pipeline.link_stats(packets)
    assert s["sample_rate_hz"] == pytest.approx(129.4, abs=0.01)
    assert s["gaps"] == 2
    assert s["lost_samples"] == 3 * 73
    assert s["longest_gap_s"] == pytest.approx(2 * step, abs=0.01)
    assert s["jitter_p95_ms"] == pytest.approx(20, abs=1)


@pytest.mark.parametrize("noise_uv", [10, 60])
def test_4_find_beats(noise_uv):
    _, truth = simulate(seconds=120, noise_uv=noise_uv, seed=7)
    found = np.asarray(pipeline.find_beats(truth["ecg"], truth["rate"])) / truth["rate"]
    real = truth["beats_s"]
    missed = sum(np.abs(found - r).min() > 0.03 for r in real)
    extra = sum(np.abs(real - f).min() > 0.03 for f in found)
    assert missed <= 1, f"missed {missed} of {len(real)} beats"
    assert extra <= 1, f"{extra} beats that aren't real"


def test_5_refine_peaks():
    x = np.arange(50)
    signal = 1000 - 40 * (x - 20.3) ** 2
    assert pipeline.refine_peaks(signal, np.array([20])) == pytest.approx([20.3])
    assert pipeline.refine_peaks(np.array([5.0, 1, 1, 1]), np.array([0, 2])) == pytest.approx([0, 2])
