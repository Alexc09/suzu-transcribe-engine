"""Plays a score into a WAV file. render.py starts this as a program of its own, so that it can end it.

    python -m suzu_transcribe_engine.orchestra --score score.musicxml --wav sound.wav --samples FOLDER --sfizz PROGRAM
        --musescore PROGRAM

FOLDER is "Sonatina Symphonic Orchestra" as `suzu-transcribe-engine setup` downloads it. On Linux it needs a screen
when the score has an instrument that the orchestra lacks, because MuseScore plays that one."""
import argparse
from pathlib import Path

from .mix import play


def main() -> None:
    parser = argparse.ArgumentParser(prog="suzu_transcribe_engine.orchestra", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--score", type=Path, required=True)
    parser.add_argument("--wav", type=Path, required=True)
    parser.add_argument("--samples", type=Path, required=True)
    parser.add_argument("--sfizz", type=Path, required=True)
    parser.add_argument("--musescore", required=True)
    parser.add_argument("--longest", type=float, default=900, help="seconds for MuseScore")
    given = parser.parse_args()
    play(given.score, given.wav, given.samples, given.sfizz, given.musescore, given.longest)


if __name__ == "__main__":
    main()
