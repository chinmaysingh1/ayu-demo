"""
Audio decoding. The iPhone app records AAC in an .m4a (MP4) file; ffmpeg turns it into the
float32 16 kHz mono array the model was trained on (same as ayu_infer.to_16k_mono).

MP4 files usually put their index ("moov" atom) at the end, so they cannot be decoded from a
pipe. The bytes go to a private temporary file that is deleted as soon as ffmpeg has read it.
Nothing is kept.
"""
from __future__ import annotations

import os
import subprocess
import tempfile

import numpy as np

SR = 16000
MAX_SECONDS = 30
# Only the containers the app (MP4/AAC) and the test scripts (WAV) send. Naming the demuxer stops ffmpeg
# from probing other formats, and the protocol whitelist stops it from opening anything but the file.
DEMUXER_FOR_MIME = {"audio/mp4": "mp4", "audio/m4a": "mp4", "audio/x-m4a": "mp4",
                    "audio/wav": "wav", "audio/x-wav": "wav", "audio/wave": "wav"}


class AudioError(ValueError):
    pass


def demuxer_for(mime: str) -> str | None:
    return DEMUXER_FOR_MIME.get((mime or "").split(";")[0].strip().lower())


def decode_to_16k_mono(data: bytes, mime: str, tmp_dir: str | None = None, timeout_s: float = 20.0) -> np.ndarray:
    demuxer = demuxer_for(mime)
    if demuxer is None:
        raise AudioError("unsupported audio type")
    if not data:
        raise AudioError("empty audio")
    fd, path = tempfile.mkstemp(prefix="voice_", suffix=".bin", dir=tmp_dir)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        # No shell, a fixed argument list, and only our own temporary file may be opened: the protocol
        # whitelist allows plain files, the named demuxer stops format probing, and enable_drefs=0 keeps
        # an MP4 from pulling in other files through its data references (also ffmpeg's default).
        demux_opts = ["-enable_drefs", "0"] if demuxer == "mp4" else []
        cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
               "-protocol_whitelist", "file", *demux_opts, "-f", demuxer, "-i", path,
               "-t", str(MAX_SECONDS), "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "pipe:1"]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=timeout_s, check=False)
        except subprocess.TimeoutExpired as e:
            raise AudioError("audio decode timed out") from e
        if proc.returncode != 0:
            raise AudioError("audio could not be decoded")
        audio = np.frombuffer(proc.stdout, dtype=np.float32)
    finally:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
    if audio.size < SR // 4:
        raise AudioError("audio too short")
    return audio[: SR * MAX_SECONDS].copy()
