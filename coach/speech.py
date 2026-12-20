from array import array
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
import wave

from .config import SpeechConfig
from .db import Database, now
from .sessions import SessionError

FORMATS = {
    "audio/wav": ("wav", "wav"),
    "audio/webm": ("webm", "matroska"),
    "audio/ogg": ("ogg", "ogg"),
    "audio/mp4": ("m4a", "mov"),
}
EXERCISES = {
    "read": ("Read aloud", "A useful architecture decision describes the problem, the trade-offs, and the conditions that would justify revisiting the decision."),
    "familiar": ("Explain a familiar topic", "How would you explain a concept you know well to someone who is new to it?"),
    "impromptu": ("Speak impromptu", "How would you spend an unexpected free afternoon?"),
    "interview": ("Practise an interview response", "How would you help a customer decide whether to automate a manual approval process?"),
}
MAX_TEXT = 20_000
WORDS = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")
RATE = 16_000


def recognize_type(content_type, header):
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    signatures = {
        "audio/wav": header[:4] == b"RIFF" and header[8:12] == b"WAVE",
        "audio/webm": header.startswith(b"\x1a\x45\xdf\xa3"),
        "audio/ogg": header.startswith(b"OggS"),
        "audio/mp4": header[4:8] == b"ftyp",
    }
    if mime not in FORMATS:
        raise SessionError(415, "This recording format is unsupported. Try another browser or type your answer.")
    if not signatures[mime]:
        raise SessionError(422, "The recording is empty or damaged. Record again or type your answer.")
    return mime


def audio_metrics(path, config):
    with wave.open(str(path), "rb") as audio:
        if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, RATE):
            raise ValueError("Audio must be normalized to 16 kHz mono PCM")
        frames = audio.getnframes()
        if not frames or frames > config.max_duration_seconds * RATE:
            raise ValueError("The recording is empty or exceeds the duration limit.")
        duration = frames / RATE
        window_size = RATE // 20
        levels = []
        total_energy = 0
        remaining = frames
        while remaining:
            samples = array("h", audio.readframes(min(remaining, window_size)))
            if len(samples) != min(remaining, window_size):
                raise ValueError("The audio is incomplete.")
            if sys.byteorder != "little":
                samples.byteswap()
            energy = sum(sample * sample for sample in samples)
            total_energy += energy
            levels.append(math.sqrt(energy / len(samples)) / 32768)
            remaining -= len(samples)
    peak = max(levels)
    floor = sorted(levels)[len(levels) // 5]
    threshold = max(0.003, min(peak * 0.2, floor * 2.5))
    silent = [level < threshold for level in levels]
    pauses = []
    leading = trailing = 0.0
    start = None
    for index, quiet in enumerate([*silent, False]):
        if quiet and start is None:
            start = index / 20
        if not quiet and start is not None:
            end = min(index / 20, duration)
            if start == 0:
                leading = end
            if end == duration and start:
                trailing = end - start
            if start > 0 and end < duration and end - start >= config.pause_seconds:
                pauses.append([round(start, 3), round(end, 3)])
            start = None
    return {
        "duration_s": round(duration, 4),
        "speech_s": round(sum(
            min(window_size, frames - index * window_size) / RATE
            for index, quiet in enumerate(silent) if not quiet
        ), 3),
        "leading_silence_s": round(leading, 3), "trailing_silence_s": round(trailing, 3),
        "pauses": pauses, "pause_threshold_s": config.pause_seconds,
        "relative_rms_dbfs": round(20 * math.log10(math.sqrt(total_energy / frames) / 32768), 1)
        if total_energy else None,
        "quality_flags": ["no_speech_detected"] if all(silent) else [],
    }


def text_metrics(text, duration, fillers):
    if not text:
        return {"words": None, "wpm": None, "fillers": None}
    tokens = WORDS.findall(text.casefold())
    counts = {}
    for phrase in fillers:
        words = WORDS.findall(phrase.casefold())
        if words:
            counts[phrase] = sum(tokens[index:index + len(words)] == words for index in range(len(tokens)))
    return {"words": len(tokens), "wpm": round(len(tokens) * 60 / duration, 1), "fillers": counts}


def canonical_pcm(source, destination, max_duration_seconds):
    with wave.open(str(source), "rb") as audio:
        if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, RATE):
            return False
        frames = audio.getnframes()
        if not frames or frames > max_duration_seconds * RATE:
            raise ValueError("The recording is empty or exceeds the duration limit.")
        # Regenerate the WAV container with only a PCM header and samples.
        # Third-party transcription decoders should not receive uploaded metadata chunks.
        with wave.open(str(destination), "wb") as output:
            output.setparams((1, 2, RATE, frames, "NONE", "not compressed"))
            remaining = frames
            while remaining:
                count = min(remaining, RATE)
                samples = audio.readframes(count)
                if len(samples) != count * 2:
                    raise ValueError("The audio is incomplete.")
                output.writeframesraw(samples)
                remaining -= count
    return True


class Speech:
    def __init__(self, db: Database, config: SpeechConfig, inference_lock, *, model_key_env=None):
        self.db = db
        self.config = config
        self.inference_lock = inference_lock
        self.model_key_env = model_key_env
        directory = (db.path.parent / "recordings").resolve()
        if sys.platform == "win32" and not str(directory).startswith("\\\\?\\"):
            # The configured data directory may already be close to MAX_PATH.
            name = str(directory)
            directory = Path("\\\\?\\UNC\\" + name[2:] if name.startswith("\\\\") else "\\\\?\\" + name)
        self.directory = directory

    def start(self):
        self.stopping = Event()
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.db.connect(write=True) as db:
            db.execute(
                """UPDATE recordings SET status = 'failed', error = ?
                   WHERE status IN ('recorded', 'transcribing')""",
                ("Analysis was interrupted. Retry when ready.",),
            )
            originals = {self.path(row).name for row in db.execute("SELECT id, mime FROM recordings")}
            for path in self.directory.iterdir():
                if path.is_file() and path.name not in originals and re.fullmatch(
                    r"[a-f0-9-]{36}\.(?:upload|wav|webm|ogg|m4a)", path.name
                ):
                    path.unlink(missing_ok=True)
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="coach-speech")

    def stop(self):
        self.stopping.set()
        self.executor.shutdown(wait=True, cancel_futures=True)

    def health(self):
        if self.config.backend != "whisper.cpp":
            return self.config.backend
        return "ready" if (
            shutil.which(self.config.whisper_cli) and self.config.model
            and Path(self.config.model).expanduser().is_file()
        ) else "unavailable"

    def path(self, row):
        return self.directory / f"{row['id']}.{FORMATS[row['mime']][0]}"

    def row(self, db, recording_id):
        row = db.execute("SELECT * FROM recordings WHERE id = ?", (recording_id,)).fetchone()
        if row is None:
            raise SessionError(404, "Recording not found")
        return row

    def view(self, row):
        view = dict(row)
        metrics = json.loads(view["audio_metrics"]) if view["audio_metrics"] else None
        if metrics:
            text = view["edited_transcript"]
            if view["transcript_source"] == "mock" and (text is None or text == view["raw_transcript"]):
                text = ""
            metrics.update(text_metrics(
                text if text is not None else view["raw_transcript"],
                metrics["duration_s"], self.config.fillers,
            ))
        view["metrics"] = metrics
        del view["audio_metrics"]
        return view

    def list(self, attempt_id):
        with self.db.connect() as db:
            return [self.view(row) for row in db.execute(
                "SELECT * FROM recordings WHERE attempt_id IS ? ORDER BY created_at DESC", (attempt_id,)
            )]

    def get(self, recording_id):
        with self.db.connect() as db:
            return self.view(self.row(db, recording_id))

    def for_session(self, session_id):
        with self.db.connect() as db:
            return [self.view(row) for row in db.execute(
                """SELECT r.* FROM recordings r JOIN attempts a ON a.id = r.attempt_id
                   JOIN questions q ON q.id = a.question_id WHERE q.session_id = ?
                   ORDER BY r.created_at DESC""", (session_id,)
            )]

    def save(self, recording_id, source, mime, *, attempt_id=None, exercise=None, comfort=None, validate=None):
        row = {"id": recording_id, "mime": mime}
        target = self.path(row)
        staged = self.directory / f"{recording_id}.upload"
        try:
            with staged.open("xb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
            with self.db.connect(write=True) as db:
                prompt = validate(db) if validate else EXERCISES[exercise][1]
                staged.replace(target)
                db.execute(
                    """INSERT INTO recordings (id, attempt_id, exercise, prompt, mime, status, comfort_before, created_at)
                       VALUES (?, ?, ?, ?, ?, 'recorded', ?, ?)""",
                    (recording_id, attempt_id, exercise, prompt,
                     mime, comfort, now()),
                )
                view = self.view(self.row(db, recording_id))
        except Exception:
            target.unlink(missing_ok=True)
            raise
        finally:
            staged.unlink(missing_ok=True)
        self.executor.submit(self.analyze, recording_id, 0)
        return view

    def edit(self, recording_id, text, comfort):
        with self.db.connect(write=True) as db:
            record = self.row(db, recording_id)
            if record["status"] in {"recorded", "transcribing"}:
                raise SessionError(409, "Wait for analysis or cancel it before editing")
            db.execute("UPDATE recordings SET edited_transcript = ?, comfort_after = ? WHERE id = ?",
                       (text, comfort, recording_id))
            return self.view(self.row(db, recording_id))

    def action(self, recording_id, action):
        with self.db.connect(write=True) as db:
            row = self.row(db, recording_id)
            retry = action == "retry"
            allowed = {"failed", "cancelled"} if retry else {"recorded", "transcribing"}
            if row["status"] not in allowed:
                raise SessionError(409, "The analysis status changed. Refresh the recording.")
            db.execute(
                "UPDATE recordings SET status = ?, error = NULL, retry_count = retry_count + ? WHERE id = ?",
                ("recorded" if retry else "cancelled", int(retry), recording_id),
            )
            view = self.view(self.row(db, recording_id))
        if retry:
            self.executor.submit(self.analyze, recording_id, view["retry_count"])
        return view

    def delete(self, recording_id):
        with self.db.connect(write=True) as db:
            row = self.row(db, recording_id)
            if row["status"] in {"recorded", "transcribing"}:
                raise SessionError(409, "Cancel analysis before deleting this recording")
            self.path(row).unlink(missing_ok=True)
            db.execute("DELETE FROM recordings WHERE id = ?", (recording_id,))

    def analyze(self, recording_id, revision):
        with self.db.connect(write=True) as db:
            changed = db.execute(
                """UPDATE recordings SET status = 'transcribing'
                   WHERE id = ? AND status = 'recorded' AND retry_count = ?""",
                (recording_id, revision),
            ).rowcount
            if not changed:
                return
            row = self.row(db, recording_id)

        def cancelled():
            if self.stopping.is_set():
                return True
            with self.db.connect() as db:
                current = db.execute("SELECT status, retry_count FROM recordings WHERE id = ?", (recording_id,)).fetchone()
                return current is None or tuple(current) != ("transcribing", revision)

        metrics = transcript = source = error = None
        try:
            with TemporaryDirectory(prefix="decode-", dir=self.directory) as scratch:
                pcm = Path(scratch) / "mono.wav"
                self.normalize(row, pcm, cancelled)
                metrics = audio_metrics(pcm, self.config)
                if "no_speech_detected" not in metrics["quality_flags"]:
                    while not self.inference_lock.acquire(timeout=0.25):
                        if cancelled():
                            return
                    try:
                        if cancelled():
                            return
                        transcript = self.transcribe(pcm, cancelled)
                    finally:
                        self.inference_lock.release()
                    if transcript is not None:
                        source = self.config.backend
                        if not transcript:
                            metrics["quality_flags"].append("empty_transcript")
                else:
                    transcript = ""
        except (OSError, wave.Error, EOFError, ValueError, subprocess.SubprocessError) as exc:
            error = str(exc) if isinstance(exc, ValueError) else (
                "Audio analysis failed. Check the recording and local speech configuration, or type your answer."
            )
        with self.db.connect(write=True) as db:
            db.execute(
                """UPDATE recordings SET status = ?, raw_transcript = ?, transcript_source = ?, error = ?,
                   audio_metrics = ? WHERE id = ? AND status = 'transcribing' AND retry_count = ?""",
                ("failed" if error else "transcript_ready", transcript, source, error,
                 json.dumps(metrics) if metrics else None, recording_id, revision),
            )

    def normalize(self, row, pcm, cancelled):
        original = self.path(row)
        if row["mime"] == "audio/wav":
            try:
                if canonical_pcm(original, pcm, self.config.max_duration_seconds):
                    return
            except (wave.Error, EOFError) as error:
                raise ValueError("The recording could not be decoded. Record again or type your answer.") from error
        ffmpeg = shutil.which(self.config.ffmpeg)
        if not ffmpeg:
            raise ValueError("Install FFmpeg for this recording format, or enter your answer as text.")
        decoded = pcm.with_name("decoded.wav")
        self.run_tool([
            ffmpeg, "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file",
            "-f", FORMATS[row["mime"]][1], "-i", str(original.resolve()), "-map", "0:a:0",
            "-map_metadata", "-1", "-map_chapters", "-1",
            "-t", str(self.config.max_duration_seconds + 0.1), "-ac", "1", "-ar", str(RATE),
            "-c:a", "pcm_s16le", str(decoded.resolve()),
        ], cancelled, "The recording could not be decoded. Record again or type your answer.")
        if not canonical_pcm(decoded, pcm, self.config.max_duration_seconds):
            raise ValueError("Audio must be normalized to 16 kHz mono PCM")

    def transcribe(self, pcm, cancelled):
        if self.config.backend == "disabled":
            return None
        if self.config.backend == "mock":
            return "Um, this is a simulated transcript for local voice practice."
        if self.health() != "ready":
            raise ValueError("Configure whisper-cli and a local model file, or enter your answer as text.")
        output = pcm.with_name("transcript")
        self.run_tool([
            shutil.which(self.config.whisper_cli), "-m", str(Path(self.config.model).expanduser().resolve()),
            "-f", str(pcm.resolve()), "-otxt", "-of", str(output.resolve()),
        ], cancelled, "Whisper could not transcribe the audio. Check the local model and retry.")
        with output.with_suffix(".txt").open(encoding="utf-8") as transcript:
            return transcript.read(MAX_TEXT).strip()

    def run_tool(self, command, cancelled, failure):
        deadline = monotonic() + self.config.timeout_seconds
        environment = os.environ.copy()
        if self.model_key_env:
            name = self.model_key_env.upper() if sys.platform == "win32" else self.model_key_env
            environment.pop(name, None)
        with subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env=environment,
        ) as process:
            try:
                while True:
                    try:
                        if process.wait(timeout=0.25):
                            raise ValueError(failure)
                        return
                    except subprocess.TimeoutExpired:
                        if cancelled():
                            raise ValueError("Analysis cancelled.")
                        if monotonic() >= deadline:
                            raise ValueError("Local audio analysis timed out. Retry or type your answer.")
            finally:
                if process.poll() is None:
                    process.kill()
