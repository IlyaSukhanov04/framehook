import json

import pytest

from framehook.transcript import TranscriptError, load_transcript, parse_captions, parse_json

SRT = """1
00:00:00,000 --> 00:00:01,000
Your edits

2
00:00:01,000 --> 00:00:02,500
<i>look</i> fine. But

3
00:01:02,000 --> 00:01:03,000
nobody stays &amp; watches.
"""


def test_srt_words_are_spread_inside_their_cue():
    t = parse_captions(SRT.replace("\n", "\r\n"))
    assert [w.text for w in t.words][:4] == ["Your", "edits", "look", "fine."]
    assert t.words[0].start == 0 and t.words[1].end == pytest.approx(1.0)
    assert t.words[2].start == pytest.approx(1.0)
    assert t.end == pytest.approx(63.0)
    assert "&" not in [w.text for w in t.words]


def test_word_level_srt_keeps_exact_times():
    t = parse_captions(
        "1\n00:00:00,120 --> 00:00:00,480\nStop\n\n"
        "2\n00:00:00,480 --> 00:00:00,900\nscrolling."
    )
    assert (t.words[1].start, t.words[1].end) == (pytest.approx(0.48), pytest.approx(0.9))


def test_vtt_without_hours():
    t = parse_captions("WEBVTT\n\n00:01.500 --> 00:02.000 align:start\nHello there.")
    assert t.start == pytest.approx(1.5)


def test_json_shapes():
    words = [{"word": " Hi", "start": 0, "end": 0.2}, {"word": "there.", "start": 0.2, "end": 0.5}]
    for data in (words, {"words": words}, {"segments": [{"words": words}]}):
        assert parse_json(data).sentences[0].text == "Hi there."
    seg = parse_json({"segments": [{"text": " Hi there.", "start": 1, "end": 2}]})
    assert seg.start == 1 and seg.end == pytest.approx(2)


def test_json_untimed_word_is_pinned_to_previous():
    t = parse_json([{"word": "about", "start": 0, "end": 0.4}, {"word": "40"}])
    assert t.words[1].start == 0.4


def test_sentence_split_respects_decimals_and_abbreviations():
    t = parse_captions(
        "00:00:00,000 --> 00:00:04,000\nIt took 3.5 hours vs. two days. Why? Because of this."
    )
    assert [s.text for s in t.sentences] == [
        "It took 3.5 hours vs. two days.", "Why?", "Because of this.",
    ]
    assert t.sentences[1].is_question


def test_unpunctuated_captions_split_on_pauses():
    t = parse_json([
        {"word": "one", "start": 0, "end": 0.3},
        {"word": "two", "start": 0.3, "end": 0.6},
        {"word": "three", "start": 1.2, "end": 1.5},
    ])
    assert [len(s) for s in t.sentences] == [2, 1]


@pytest.mark.parametrize("name, body", [
    ("a.srt", "just some text"),
    ("a.json", "{not json"),
    ("a.json", json.dumps({"foo": 1})),
    ("a.json", json.dumps({"words": [{"start": 1}]})),
    ("a.json", json.dumps([])),
])
def test_bad_files_raise_transcript_error(tmp_path, name, body):
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    with pytest.raises(TranscriptError):
        load_transcript(path)
