import json
from pathlib import Path

from agent.music import Music, collect_music, parse_nowplaying


def test_all_requested_nowplaying_fields(monkeypatch):
    sample = Path(__file__).with_name("fixtures").joinpath("nowplaying.json").read_text()

    def command(argv, timeout):
        assert argv == [
            "nowplaying-cli", "get", "--json",
            "title", "artist", "album", "playbackRate", "duration", "elapsedTime",
        ]
        return sample

    monkeypatch.setattr("agent.music.command_output", command)
    result = collect_music()
    assert result["title"] == "Fixture Song"
    assert result["artist"] == "Fixture Artist"
    assert result["album"] == "Fixture Album"
    assert result["playback_rate"] == 1
    assert result["duration_seconds"] == 196.5
    assert result["elapsed_seconds"] == 26.05
    assert result["sampled_at"] is not None
    paused = {**json.loads(sample), "playbackRate": 0}
    assert parse_nowplaying(json.dumps(paused))["playback_rate"] == 0


def test_no_playback_is_a_valid_empty_result():
    assert parse_nowplaying("")["title"] is None
    assert parse_nowplaying('{"title":null,"playbackRate":null}')["playback_rate"] is None


def test_missing_position_estimates_from_observed_track_change_and_follows_pause(monkeypatch):
    song = {"title": "歌曲", "artist": "歌手", "album": "专辑", "duration": 217, "elapsedTime": 0, "playbackRate": 1}
    next_song = {**song, "title": "下一首"}
    samples = iter([song, song, {**next_song, "playbackRate": None}, next_song, next_song, {**next_song, "playbackRate": 0},
                    {**next_song, "playbackRate": 0}, {**next_song, "elapsedTime": 43}, {}])
    clock = iter(range(0, 18, 2))
    monkeypatch.setattr("agent.music.command_output", lambda *args, **kwargs: json.dumps(next(samples)))
    monkeypatch.setattr("agent.music.time.monotonic", lambda: next(clock))
    music = Music()
    assert music()["elapsed_seconds"] is None
    assert music()["playback_state"] == "playing"
    assert music()["playback_state"] == "unknown"
    changed = music()
    assert changed["position_source"] == "estimated" and changed["elapsed_seconds"] == 0
    assert music()["elapsed_seconds"] == 2
    paused = music()
    assert paused["playback_state"] == "paused" and paused["elapsed_seconds"] == 4
    assert music()["elapsed_seconds"] == 4
    measured = music()
    assert measured["position_source"] == "reported" and measured["elapsed_seconds"] == 43
    assert music()["playback_state"] == "idle"
