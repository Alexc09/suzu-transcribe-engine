"""The command line.

    suzu-transcribe-engine song.musicxml -o song.mp3 [--wav song.wav]
    suzu-transcribe-engine setup
"""
import argparse
import shutil
import sys
from pathlib import Path

from . import __version__, tools
from .render import NoScreen, make_sound


def setup(download: bool) -> int:
    """Downloads the recordings and checks the programs. 0 when everything is there."""
    print(f"Cache folder: {tools.cache()}")
    missing = []
    if download:
        print(f"Downloading Sonatina Symphonic Orchestra, commit {tools.SONATINA_COMMIT} (only the files used) ...",
              flush=True)
        try:
            print(f"  ok: {tools.download_sonatina()}")
        except (OSError, RuntimeError) as error:
            print(f"  failed: {error}")
            missing.append("the recordings")
    elif not tools.samples().is_dir():
        missing.append("the recordings (run setup without --no-download)")
    if sfizz := tools.find_sfizz():
        print(f"sfizz_render: {sfizz}")
    else:
        missing.append(tools.sfizz_steps())
    if musescore := tools.find_musescore():
        version = tools.musescore_version(musescore)
        print(f"MuseScore: {musescore} (version {version or 'unknown'})")
        if version != tools.MUSESCORE_VERSION:
            print(f"  note: the site uses {tools.MUSESCORE_VERSION}; another version can sound different.")
    else:
        missing.append(tools.musescore_steps())
    if shutil.which("ffmpeg"):
        print(f"ffmpeg: {shutil.which('ffmpeg')}")
    else:
        missing.append(tools.ffmpeg_steps())
    if sys.platform.startswith("linux") and not shutil.which("Xvfb"):
        print("note: without a screen (no DISPLAY), MuseScore needs Xvfb: sudo apt-get install xvfb")
    if missing:
        print("\nStill needed:\n" + "\n\n".join(f"- {item}" for item in missing))
        return 1
    print("\nReady.")
    return 0


def sound(given: argparse.Namespace) -> int:
    musescore = given.musescore or tools.find_musescore()
    if not musescore:
        print("MuseScore was not found. Run: suzu-transcribe-engine setup", file=sys.stderr)
        return 1
    sfizz, samples = given.sfizz or tools.find_sfizz(), given.samples or tools.samples()
    if not given.musescore_only and (not sfizz or not samples.is_dir()):
        print("sfizz_render or the recordings were not found. Run: suzu-transcribe-engine setup", file=sys.stderr)
        return 1
    try:
        player = make_sound(given.score, given.output, musescore, samples, sfizz, given.wav, given.musescore_only)
    except (ValueError, RuntimeError, OSError, NoScreen) as error:
        print(error, file=sys.stderr)
        return 1
    print(f"{given.output} (played by {player})")
    return 0


def main(arguments: list[str] | None = None) -> None:
    arguments = sys.argv[1:] if arguments is None else arguments
    if arguments[:1] == ["setup"]:
        parser = argparse.ArgumentParser(prog="suzu-transcribe-engine setup",
                                         description="Downloads the recordings and checks sfizz, MuseScore and ffmpeg.")
        parser.add_argument("--no-download", action="store_true", help="only check what is installed")
        sys.exit(setup(not parser.parse_args(arguments[1:]).no_download))
    parser = argparse.ArgumentParser(
        prog="suzu-transcribe-engine", epilog="First run: suzu-transcribe-engine setup",
        description="Makes the MP3 of a MusicXML score from the transcription site, with the site's orchestra sound.")
    parser.add_argument("score", type=Path, help="the MusicXML file (.musicxml, not compressed .mxl)")
    parser.add_argument("-o", "--output", type=Path, required=True, help="the MP3 file to write")
    parser.add_argument("--wav", type=Path, help="also write the sound before the MP3 step (its loudness not yet set)")
    parser.add_argument("--musescore", help="the MuseScore program, if it is not found by itself")
    parser.add_argument("--sfizz", type=Path, help="the sfizz_render program, if it is not found by itself")
    parser.add_argument("--samples", type=Path, help=f"the '{tools.SONATINA_FOLDER}' folder, if not in the cache")
    parser.add_argument("--musescore-only", action="store_true",
                        help="MuseScore's own sounds play everything (no sfizz needed; not the site's usual sound)")
    parser.add_argument("--version", action="version", version=__version__)
    sys.exit(sound(parser.parse_args(arguments)))
