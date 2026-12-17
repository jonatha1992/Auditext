import numpy as np

from infrastructure.audio.telephone_preprocess import preprocess_telephone


def test_preserves_length_and_bounds_values():
    samples = np.linspace(-0.5, 0.5, 16000, dtype=np.float32)
    processed = preprocess_telephone(samples)
    assert processed.shape == samples.shape
    assert np.isfinite(processed).all()
    assert np.max(np.abs(processed)) <= 1.0


def test_rejects_50hz_and_preserves_1khz():
    sr = 16000
    t = np.arange(sr, dtype=np.float32) / sr
    mixed = (np.sin(2 * np.pi * 50 * t) + np.sin(2 * np.pi * 1000 * t)).astype(np.float32)
    before, after = np.fft.rfft(mixed), np.fft.rfft(preprocess_telephone(mixed, sr))
    assert abs(after[50]) ** 2 < abs(before[50]) ** 2 * 0.1
    assert abs(after[1000]) ** 2 > 0


def test_empty_input_and_bad_rate():
    assert preprocess_telephone(np.array([], dtype=np.float32)).size == 0
    try:
        preprocess_telephone(np.zeros(10), 0)
    except ValueError:
        return
    raise AssertionError("sr=0 debía fallar")
