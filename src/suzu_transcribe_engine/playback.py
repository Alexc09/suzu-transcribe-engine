"""MuseScore opens the score and turns it into a PDF, a sound file or a file for another program."""
import contextlib
import os
import signal
import subprocess
import tempfile
from pathlib import Path

LONGEST_RUN_SECONDS = 900


def end_group(program: subprocess.Popen) -> None:
    """Ends a program that was started with start_new_session, and every program that it started itself."""
    with contextlib.suppress(ProcessLookupError, PermissionError):  # nothing of it runs any more
        os.killpg(program.pid, signal.SIGKILL)
    program.wait()


def export(musescore: str, score: Path, target: Path, longest_seconds: float = LONGEST_RUN_SECONDS,
           **environment: str) -> Path:
    """The end of the target's name says what kind of file it is. Raises RuntimeError when there is no whole file."""
    target.unlink(missing_ok=True)
    with tempfile.TemporaryFile() as told:  # a file, because a pipe stays open as long as any child of MuseScore lives
        program = subprocess.Popen([musescore, "-o", str(target), str(score)], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=told, start_new_session=True,
                                   env={**os.environ, **environment})
        try:
            code = program.wait(longest_seconds)
        except subprocess.TimeoutExpired:
            code = "too slow"
        finally:
            end_group(program)
        if code or not target.exists() or not target.stat().st_size:
            target.unlink(missing_ok=True)
            told.seek(0)
            words = told.read().decode(errors="replace")[-600:]
            raise RuntimeError(f"MuseScore could not export {target.name} (code {code}): {words}")
    return target
