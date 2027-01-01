"""Decode Polar H10 packets, measure the Bluetooth link and detect heartbeats."""
import numpy as np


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
    """Return the sample positions of the heartbeats (R peaks) in `ecg`.

    The result is a sorted numpy integer array.
    """
    raise NotImplementedError


def refine_peaks(ecg, beats):
    """Place each beat between samples, for better timing.

    Samples are about 7.7 ms apart, so a whole-number position can be several ms off.
    Returns the refined positions as floats.
    """
    raise NotImplementedError
