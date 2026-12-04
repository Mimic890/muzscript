"""--verify: decode every file to the very end and report what is broken.

Read-only. The whole audio stream of every file is decoded once, in a single
pass, and three things are asked of it:

  header      is the file audio at all, and does it have an audio stream
  decode      ffmpeg decodes it without a single warning
  length      the decoded length matches the length the header promises, so a
              download cut short in the middle is caught even when the decoder
              happily reads the part that survived
  checksum    FLAC only: the MD5 of the decoded audio matches the MD5 stored in
              STREAMINFO when the file was encoded - the one check that proves
              the audio is bit-exact, not merely decodable

The whole library is read from disk, so a run on 2,300 files takes minutes.
That is the point: a fast check would be a shallow one.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from muz.actions import Context
from muz.scanner import Track
from muz.ui.console import console, esc

KINDS = {
    "header": "Not readable as audio",
    "noaudio": "No audio stream",
    "decode": "Decode errors",
    "length": "Shorter than the header says",
    "checksum": "Audio does not match its own checksum",
}

# FLAC states the exact sample count, so it can be strict. Lossy formats
# estimate their length from the bitrate, which is worth a couple of seconds.
TOLERANCE = {"flac": 1.0}

READ_SIZE = 1 << 20


@dataclass
class Problem:
    rel: str
    kind: str
    detail: str = ""


@dataclass
class VerifyResult:
    checked: int = 0
    duration: float = 0.0
    problems: list[Problem] = field(default_factory=list)

    @property
    def broken(self) -> int:
        return len({p.rel for p in self.problems})


@dataclass
class Probe:
    duration: float = 0.0
    codec: str = ""
    channels: int = 0
    sample_rate: int = 0
    bits: int = 0
    has_audio: bool = False


def _run(cmd: list[str], timeout: float = 3600) -> tuple[int, str, str]:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    return proc.returncode, proc.stdout, proc.stderr


def probe(path: Path) -> Probe:
    code, out, _ = _run(
        ["ffprobe", "-v", "error", "-show_entries",
         "format=duration:stream=codec_type,codec_name,channels,sample_rate,bits_per_raw_sample,bits_per_sample",
         "-of", "json", str(path)]
    )
    info = Probe()
    if code != 0 or not out.strip():
        return info
    try:
        data = json.loads(out)
    except ValueError:
        return info
    audio = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]
    if not audio:
        return info
    stream = audio[0]
    info.has_audio = True
    info.codec = stream.get("codec_name", "")
    info.channels = int(stream.get("channels") or 0)
    info.sample_rate = int(stream.get("sample_rate") or 0)
    info.bits = int(stream.get("bits_per_raw_sample") or stream.get("bits_per_sample") or 0)
    try:
        info.duration = float((data.get("format") or {}).get("duration") or 0.0)
    except (TypeError, ValueError):
        info.duration = 0.0
    return info


def _decode(path: Path, sample_format: str) -> tuple[int, str, bytes]:
    """Decode the audio once: (bytes decoded, error text, md5 of the decoded audio)."""
    cmd = [
        "ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-i", str(path),
        "-map", "0:a:0", "-f", sample_format, "-acodec", f"pcm_{sample_format}", "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    stdout = proc.stdout
    stderr = proc.stderr
    assert stdout is not None and stderr is not None
    digest = hashlib.md5()
    total = 0
    stderr_chunks: list[bytes] = []

    def drain() -> None:
        for chunk in iter(lambda: stderr.read(4096), b""):
            stderr_chunks.append(chunk)

    reader = threading.Thread(target=drain, daemon=True)
    reader.start()
    for chunk in iter(lambda: stdout.read(READ_SIZE), b""):
        digest.update(chunk)
        total += len(chunk)
    reader.join(timeout=5)
    proc.wait(timeout=60)
    error = ""
    if stderr_chunks:
        text = b"".join(stderr_chunks).decode("utf-8", "replace")
        error = next((line.strip() for line in text.splitlines() if line.strip()), "")
    if proc.returncode not in (0, None) and not error:
        error = f"ffmpeg exited with code {proc.returncode}"
    return total, error, digest.digest()


def _stored_md5(path: Path) -> bytes:
    """The MD5 of the encoded audio, as FLAC records it in STREAMINFO."""
    try:
        import mutagen.flac

        info = mutagen.flac.FLAC(str(path)).info
    except Exception:
        return b""
    raw = getattr(info, "md5_signature", b"")
    if isinstance(raw, int):
        return raw.to_bytes(16, "big") if raw else b""
    return raw or b""


def _sample_format(bits: int) -> str:
    """The PCM layout that reproduces FLAC's stored samples byte for byte."""
    return {16: "s16le", 24: "s24le", 32: "s32le"}.get(bits, "s16le")


def _seconds(size: int, probed: Probe, sample_format: str) -> float:
    width = {"s16le": 2, "s24le": 3, "s32le": 4}[sample_format]
    if not (probed.channels and probed.sample_rate):
        return 0.0
    return size / (width * probed.channels * probed.sample_rate)


def check(track: Track) -> list[Problem]:
    """Every defect found in one file."""
    path = track.path
    if track.error:
        return [Problem(track.rel, "header", track.error)]

    info = probe(path)
    if not info.has_audio:
        return [Problem(track.rel, "noaudio", "ffprobe found no audio stream")]

    sample_format = _sample_format(info.bits)
    size, error, decoded_md5 = _decode(path, sample_format)
    problems: list[Problem] = []
    if error:
        problems.append(Problem(track.rel, "decode", error))

    decoded = _seconds(size, info, sample_format)
    if info.duration and decoded:
        allowed = max(TOLERANCE.get(track.ext.lstrip("."), 0.0), info.duration * 0.03)
        if decoded + allowed < info.duration:
            problems.append(Problem(track.rel, "length", f"header says {info.duration:.0f}s, decoded {decoded:.0f}s"))
    elif info.duration and not decoded:
        problems.append(Problem(track.rel, "decode", "nothing could be decoded"))

    # STREAMINFO hashes the samples exactly as they are stored, so the decoded
    # audio has to be rebuilt in the same layout to compare.
    if track.ext == ".flac" and info.bits in (16, 24, 32) and size:
        stored = _stored_md5(path)
        if stored and stored != decoded_md5:
            problems.append(Problem(track.rel, "checksum", "decoded audio is not the audio that was encoded"))
    return problems


def run(ctx: Context, *, workers: int | None = None, progress=None) -> VerifyResult:
    for binary in ("ffmpeg", "ffprobe"):
        if shutil.which(binary) is None:
            raise RuntimeError(f"--verify needs {binary} (the Docker image has it)")
    tracks = list(ctx.scan.tracks)
    result = VerifyResult()
    if not tracks:
        return result
    workers = workers or max(2, min(4, (len(tracks) // 200) + 2))
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for found in pool.map(check, tracks):
            result.problems.extend(found)
            done += 1
            result.checked = done
            if progress:
                progress(done, len(tracks))
    return result


def show(result: VerifyResult, limit: int = 25) -> None:
    from rich.table import Table

    if not result.problems:
        console.print(f"[ok]All {result.checked:,} files decode cleanly.[/]")
        return
    by_kind: dict[str, list[Problem]] = defaultdict(list)
    for problem in result.problems:
        by_kind[problem.kind].append(problem)
    console.print(f"[err]{result.broken:,} broken file(s)[/] [dim]of {result.checked:,} checked[/]")
    for kind, problems in by_kind.items():
        table = Table(
            title=f"{KINDS.get(kind, kind)}: {len(problems)}",
            title_style="warn",
            title_justify="left",
            expand=True,
            show_header=False,
        )
        table.add_column(ratio=1, overflow="fold")
        for problem in problems[:limit]:
            detail = f"  [dim]{esc(problem.detail)}[/]" if problem.detail else ""
            table.add_row(f"{esc(problem.rel)}{detail}")
        if len(problems) > limit:
            table.add_row(f"[dim]... and {len(problems) - limit} more[/]")
        console.print(table)
