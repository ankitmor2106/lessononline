from app.audio.transcribe import repair_words


def test_repairs_nonfinite_duplicate_and_out_of_order_times() -> None:
    fixed = repair_words([
        {"word": "a", "start": 1.0, "end": 1.2},
        {"word": "b", "start": float("nan"), "end": float("nan")},
        {"word": "c", "start": 0.5, "end": 0.4},
    ], 2.0)
    assert len(fixed) == 3
    assert all(left.start < right.start for left, right in zip(fixed, fixed[1:]))
    assert all(word.start <= word.end for word in fixed)
    assert all(0 <= word.start <= 2.0 and 0 <= word.end <= 2.0 for word in fixed)


def test_missing_timestamps_interpolate_and_keep_words() -> None:
    words = repair_words([{"text": "one", "start": 0, "end": .2},
                          {"text": "two"}, {"text": "three", "start": .8, "end": 1}], 1.0)
    assert [word.text for word in words] == ["one", "two", "three"]
    assert words[1].start <= words[1].end
