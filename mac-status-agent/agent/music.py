import json
import time

from .common import CollectionError, command_output, number, utc_now
from .schema import EMPTY

FIELDS = ("title", "artist", "album", "playbackRate", "duration", "elapsedTime")


def parse_nowplaying(output):
    if not output.strip():
        return dict(EMPTY["music"])
    data = json.loads(output)
    if not isinstance(data, dict):
        raise CollectionError("nowplaying-cli 返回格式不符合预期")
    title = data.get("title")
    if not isinstance(title, str) or not title.strip():
        return dict(EMPTY["music"])

    def nonnegative(key):
        value = number(data.get(key))
        return value if value is not None and value >= 0 else None

    return {
        "title": title, "artist": data.get("artist") if isinstance(data.get("artist"), str) else None,
        "album": data.get("album") if isinstance(data.get("album"), str) else None,
        "playback_rate": nonnegative("playbackRate"), "duration_seconds": nonnegative("duration"),
        "elapsed_seconds": nonnegative("elapsedTime"), "sampled_at": None,
    }


def collect_music():
    try:
        output = command_output(["nowplaying-cli", "get", "--json", *FIELDS], timeout=1.8)
    except FileNotFoundError:
        return {"status": "unavailable", "error": "未安装 nowplaying-cli", "updated_at": None}
    return {**parse_nowplaying(output), "sampled_at": utc_now()}


class Music:
    def __init__(self):
        self.track = None
        self.last_at = None
        self.last_rate = 0
        self.last_reported = None
        self.position = None
        self.source = None
        self.observed_change = False

    def __call__(self):
        sample = collect_music()
        now = time.monotonic()
        title = sample.get("title")
        track = (title, sample.get("artist"), sample.get("album")) if title else None
        rate = sample.get("playback_rate")
        reported = sample.get("elapsed_seconds")
        duration = sample.get("duration_seconds")
        continuous = self.last_at is not None and now - self.last_at <= 6
        same_track = bool(track and track == self.track and continuous)

        if not same_track:
            self.position = self.source = None
            self.observed_change = bool(track and track != self.track and continuous)

        if track and reported is not None and reported > 0 and (
            not same_track or reported != self.last_reported or self.source != "reported"
        ):
            self.position, self.source = reported, "reported"
        elif same_track and self.position is not None:
            self.position += (now - self.last_at) * self.last_rate
        elif self.observed_change and rate is not None and rate > 0:
            # A new track can arrive before macOS supplies its playback rate.
            self.position, self.source = 0, "estimated"

        if self.position is not None:
            self.observed_change = False
            if duration:
                self.position = min(self.position, duration)
        self.track, self.last_at, self.last_rate = track, now, rate or 0
        self.last_reported = reported
        state = "idle" if not title else "unknown" if rate is None else "playing" if rate > 0 else "paused"
        return {**sample, "playback_state": state, "elapsed_seconds": self.position, "position_source": self.source}
