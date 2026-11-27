"""Bounded, channel-linked gain riding used by master_episode.py. Requires NumPy."""
import numpy as np

SAMPLE_RATE = 48000
HOP = 4800


def gain_envelope(samples):
    """Return gain in dB at 100 ms frame centers; samples are (frames, channels).

    Use three seconds of active-speech energy and smooth the gain over time.
    Gaps do not count toward speech energy. Both channels get the same gain.
    """
    n = len(samples) // HOP
    if n == 0:
        return np.zeros(1)
    frames = samples[:n * HOP].reshape(n, HOP, -1)
    power = np.mean(frames * frames, axis=(1, 2), dtype=np.float64)
    active = 10 * np.log10(power + 1e-15) > -44
    # Explicit padding preserves the envelope length even for short recordings.
    window = np.ones(31)
    count = np.convolve(np.pad(active.astype(float), (15, 15)), window, mode='valid')
    energy = np.convolve(np.pad(power * active, (15, 15)), window, mode='valid')
    average = energy / np.maximum(count, 1)
    valid = count >= 5
    if not np.any(valid):
        return np.zeros(n)
    desired = np.clip(-26 - 10 * np.log10(average + 1e-15), -6, 4)
    indices = np.arange(n)
    ride = np.interp(indices, indices[valid], desired[valid])
    kernel = np.exp(-0.5 * (np.arange(-15, 16) / 6) ** 2)
    kernel /= kernel.sum()
    return np.convolve(np.pad(ride, (15, 15), mode='edge'), kernel, mode='valid')


def ride_file(source, destination, channels):
    """Read/write native-channel float32 PCM; preserve every sample and the image."""
    samples = np.memmap(source, dtype='<f4', mode='r').reshape(-1, channels)
    if len(samples) == 0:
        raise ValueError('Interview contains no audio samples')
    ride = gain_envelope(samples)
    centers = (np.arange(len(ride)) + 0.5) * HOP
    with open(destination, 'wb') as output:
        for start in range(0, len(samples), SAMPLE_RATE * 30):
            end = min(start + SAMPLE_RATE * 30, len(samples))
            gain = np.interp(np.arange(start, end), centers, ride)
            leveled = samples[start:end] * np.power(10, gain[:, None] / 20)
            leveled.astype('<f4').tofile(output)
    return dict(zip(('p5_db', 'median_db', 'p95_db'),
                    map(float, np.percentile(ride, [5, 50, 95]))))
