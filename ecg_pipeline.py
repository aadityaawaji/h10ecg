"""Decode Polar H10 packets, measure the Bluetooth link and detect heartbeats."""
import numpy as np
from scipy.signal import butter, find_peaks, sosfiltfilt


def decode_ecg(packet: bytes):
    """Turn one raw ECG packet into (timestamp_ns, samples).

    Byte layout (every number is little-endian):
      byte 0       measurement type, 0 means ECG
      bytes 1-8    timestamp, unsigned, in nanoseconds
      byte 9       frame type, 0 means plain 3-byte samples
      bytes 10...  samples, 3 bytes each, SIGNED, in microvolts
    Raise ValueError if it isn't ECG, isn't frame type 0, or the sample bytes
    don't divide evenly by 3.
    """
    if len(packet) < 10:
        raise ValueError
    measurement_type = packet[0]
    timestamp = packet[1:9]
    frame_type = packet[9]
    timestamp = int.from_bytes(timestamp, "little")
    sample_bytes = packet[10:]
    if len(sample_bytes) % 3 != 0:
        raise ValueError
    if measurement_type != 0:
        raise ValueError
    if frame_type != 0 :
        raise ValueError
    samples = []
    for i in range (0, len(sample_bytes),3):
        chunk = sample_bytes[i: i+ 3]
        samples.append(int.from_bytes(chunk, "little", signed=True))
    return (timestamp, samples)


def decode_hr(packet: bytes):
    """Turn one standard Bluetooth heart rate packet into (bpm, rr_ms_list).

      byte 0       flags. bit 0: bpm takes 2 bytes instead of 1
                          bit 3: a 2-byte "energy" field follows bpm
                          bit 4: beat-to-beat (RR) values follow
      then bpm, then energy if present, then 2-byte unsigned RR values

    RR values arrive in units of 1/1024 second and are returned in milliseconds.
    """
    flags = packet[0]
    offset = 1
    if flags & (1 << 0):
        # BPM takes two bytes when bit 0 is on.
        heart_rate = int.from_bytes(packet[offset:offset + 2], "little")
        offset += 2
    else:
        heart_rate = packet[offset]
        offset += 1
    if flags & (1 << 3):
        offset += 2
    rr_ms_list = []
    if flags & (1 << 4):
        for i in range(offset, len(packet), 2):
            rr = int.from_bytes(packet[i:i+2], "little")
            rr_ms_list.append(rr*1000 /1024)
    return (heart_rate, rr_ms_list)


def link_stats(packets):
    """Measure the Bluetooth link.

    `packets` is a list of (arrival_s, timestamp_ns, n_samples) in arrival order.
    arrival_s is the recorder's clock; timestamp_ns is the strap's clock.

    For each packet after the first:
      dt = time since the previous packet on the strap's clock, in seconds
      da = time since the previous packet on the recorder's clock, in seconds

    Returns a dict:
      sample_rate_hz  1 / median(dt / n_samples)
      lost_samples    for each gap, round(dt * rate) - n_samples, added up
      gaps            how many packets had dt more than 1.5x what n_samples explains
      longest_gap_s   the biggest (dt - n_samples / rate) among gaps, or 0.0
      jitter_p95_ms   95th percentile of |da - dt| in ms, leaving out the gaps
    """
    if len(packets) < 2:
        raise ValueError("At least two packets are needed")

    strap_deltas = []
    arrival_deltas = []
    sample_counts = []
    for i in range(1, len(packets)):
        previous = packets[i - 1]
        current = packets[i]

        arrival_s, timestamp_ns, n_samples = current
        previous_arrival_s, previous_timestamp_ns, _ = previous

        dt = (timestamp_ns - previous_timestamp_ns) / 1e9
        da = arrival_s - previous_arrival_s

        strap_deltas.append(dt)
        arrival_deltas.append(da)
        sample_counts.append(n_samples)

    seconds_per_sample = [dt / count for dt, count in zip(strap_deltas, sample_counts)]
    rate = 1 / np.median(seconds_per_sample)

    lost_samples = 0
    gaps = 0
    longest_gap_s = 0.0
    jitter_ms = []

    for dt, da, count in zip(strap_deltas, arrival_deltas, sample_counts):
        expected_duration = count / rate
        if dt > 1.5 * expected_duration:
            gaps += 1
            lost_samples += round(dt * rate) - count
            longest_gap_s = max(longest_gap_s, dt - expected_duration)
        else:
            jitter_ms.append(abs(da - dt) * 1000)

    return {
        "sample_rate_hz": float(rate),
        "lost_samples": lost_samples,
        "gaps": gaps,
        "longest_gap_s": float(longest_gap_s),
        "jitter_p95_ms": float(np.percentile(jitter_ms, 95)) if jitter_ms else 0.0,
    }



def find_beats(ecg, rate):
    """Return estimated heartbeat positions as sample indices.

    A narrow filter identifies candidates; a wider filter locates the strongest
    local deflection. Downward deflections can therefore be selected too.
    """
    signal = np.asarray(ecg, dtype=float)
    if signal.ndim != 1 or not np.all(np.isfinite(signal)):
        raise ValueError("ECG must be a one-dimensional array of finite values")
    if not np.isfinite(rate) or rate <= 80:
        raise ValueError("Sample rate must be greater than 80 Hz")
    # The zero-phase filters need enough samples for their edge padding.
    if len(signal) <= 27:
        return np.array([], dtype=int)

    detection_filter = butter(3, [5, 15], btype="bandpass", fs=rate, output="sos")
    location_filter = butter(3, [0.5, 40], btype="bandpass", fs=rate, output="sos")
    detection = sosfiltfilt(detection_filter, signal)
    location = sosfiltfilt(location_filter, signal)

    # Sharp changes have high slope energy. Smooth it to group each QRS complex.
    energy = np.gradient(detection) ** 2
    window = max(1, round(0.12 * rate))
    energy = np.convolve(energy, np.ones(window) / window, mode="same")
    if not np.any(energy > 0):
        return np.array([], dtype=int)
    candidates, _ = find_peaks(energy, height=0.15 * np.max(energy),
                               distance=max(1, round(0.3 * rate)))

    # Search around each candidate for the largest deflection from the local baseline.
    radius = max(1, round(0.1 * rate))
    beats = []
    for candidate in candidates:
        start = max(0, candidate - radius)
        end = min(len(signal), candidate + radius + 1)
        segment = location[start:end]
        baseline = np.median(segment)
        beats.append(start + int(np.argmax(np.abs(segment - baseline))))
    return np.unique(np.asarray(beats, dtype=int))


def refine_peaks(ecg, beats):
    """Place each beat between samples, for better timing.

    Samples are about 7.7 ms apart, so a whole-number position can be several ms off.
    Returns the refined positions as floats.
    """
    raise NotImplementedError
