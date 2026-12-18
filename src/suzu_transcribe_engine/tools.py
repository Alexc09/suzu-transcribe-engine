"""Finds the programs and the recordings that the sound needs, and downloads the recordings.

The recordings of Sonatina Symphonic Orchestra come from their source on GitHub, at one fixed commit, and only the
files that the score instruments use (data/orchestra/instruments.json). They are never part of this package.
"""
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .orchestra.mix import instruments
from .orchestra.sampler import Library

SONATINA_REPO = "https://github.com/peastman/sso.git"
SONATINA_COMMIT = "64a66eda18c5cc1039a56c902d0555df56742300"
SONATINA_FOLDER = "Sonatina Symphonic Orchestra"
SFIZZ_VERSION, SFIZZ_COMMIT = "1.2.3", "4e70dc0bef53b41f2853ed46e26f5911114c92d0"
MUSESCORE_VERSION = "4.7.8"
APPIMAGE = "MuseScore-Studio-4.7.8.261202124-x86_64.AppImage"
APPIMAGE_SHA256 = "afd44bd4917225b6ec6e7030ed2e9085250ac5f33e5ff617d7f9cdab7b4d5979"
MAC_MUSESCORE = "/Applications/MuseScore 4.app/Contents/MacOS/mscore"
VERSION_SECONDS = 60


def cache() -> Path:
    """Where the recordings, sfizz_render and (on Linux) MuseScore are kept. SUZU_ENGINE_CACHE changes it."""
    if given := os.environ.get("SUZU_ENGINE_CACHE"):
        return Path(given).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library/Caches/suzu-transcribe-engine"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "suzu-transcribe-engine"
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "suzu-transcribe-engine"


def samples() -> Path:
    return cache() / "sso" / SONATINA_FOLDER


def find_sfizz() -> Path | None:
    for found in (cache() / "sfizz_render", shutil.which("sfizz_render")):
        if found and Path(found).is_file() and os.access(found, os.X_OK):
            return Path(found)
    return None


def find_musescore() -> str | None:
    known = [cache() / "musescore/AppRun", MAC_MUSESCORE, *(shutil.which(name) for name in
                                                             ("mscore4portable", "musescore4", "mscore", "musescore"))]
    return next((str(path) for path in known if path and Path(path).is_file() and os.access(path, os.X_OK)), None)


def musescore_version(musescore: str) -> str | None:
    """"MuseScore4 4.7.8" -> "4.7.8"."""
    try:
        run = subprocess.run([musescore, "--version"], capture_output=True, text=True, timeout=VERSION_SECONDS,
                             stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.search(r"(\d+\.\d+\.\d+)", run.stdout + run.stderr)
    return found[1] if found else None


# --- the recordings --------------------------------------------------------------------------------------------------

def used_files(folder: Path, known: list[str]) -> list[str]:
    """The names in `known` (paths inside the Sonatina folder) that the instruments use. folder needs only the .sfz
    files. Raises RuntimeError when a recording that is used is not in the list."""
    with tempfile.TemporaryDirectory() as work:
        library = Library(folder, Path(), Path(work))
        wanted = tuple(sorted(set().union(*(library.recordings(patch) for info in instruments().values()
                                            for patch in [*info["patches"].values(),
                                                          *info.get("solo", {"patches": {}})["patches"].values()]))))
    used = [name for name in known if name.lower().startswith(wanted)]
    if missing := [start for start in wanted if not any(name.lower().startswith(start) for name in used)]:
        raise RuntimeError(f"not in the recordings: {missing}")
    return used


def _git(*arguments: str, cwd: Path, given: str | None = None) -> str:
    run = subprocess.run(["git", *arguments], cwd=cwd, input=given, capture_output=True, text=True, check=False)
    if run.returncode:
        raise RuntimeError(f"git {' '.join(arguments[:2])}: {run.stderr[-600:]}")
    return run.stdout


def download_sonatina() -> Path:
    """Fetches the pinned commit: first the instrument files (.sfz), then only the recordings that they use. git checks
    each file against the commit. Running it again finishes or repairs an earlier download."""
    if not shutil.which("git"):
        raise RuntimeError("git is needed: https://git-scm.com/downloads")
    repo = cache() / "sso"
    if not (repo / ".git").exists():
        repo.mkdir(parents=True, exist_ok=True)
        _git("init", "-q", cwd=repo)
        _git("remote", "add", "origin", SONATINA_REPO, cwd=repo)
    _git("config", "core.quotepath", "off", cwd=repo)
    _git("fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", SONATINA_COMMIT, cwd=repo)
    _git("sparse-checkout", "set", "--no-cone", "/LICENSE", "*.sfz", "*.txt", cwd=repo)
    _git("checkout", "-q", "--detach", "FETCH_HEAD", cwd=repo)
    folder = repo / SONATINA_FOLDER
    known = _git("ls-tree", "-r", "--name-only", "HEAD", cwd=folder).splitlines()
    used = used_files(folder, known)
    _git("sparse-checkout", "add", "--stdin", cwd=repo, given="".join(f"/{SONATINA_FOLDER}/{name}\n" for name in used))
    changed = [line for line in _git("status", "--porcelain", cwd=repo).splitlines() if not line.startswith("??")]
    if changed or _git("rev-parse", "HEAD", cwd=repo).strip() != SONATINA_COMMIT:
        raise RuntimeError(f"the recordings differ from commit {SONATINA_COMMIT}: {changed[:5]}")
    return folder


# --- what to install -------------------------------------------------------------------------------------------------

def sfizz_steps() -> str:
    first = ("xcode-select --install   # the compiler, once\n    brew install cmake          # https://brew.sh"
             if sys.platform == "darwin" else
             "sudo apt-get install cmake g++ make git pkg-config   # Debian, Ubuntu; other Linux: the same tools")
    return f"""sfizz {SFIZZ_VERSION} (the sampler; https://sfz.tools/sfizz/). This tool needs its command-line player
  sfizz_render; build it from the source, as the site does:
    {first}
    git clone --depth 1 --branch {SFIZZ_VERSION} --recurse-submodules --shallow-submodules \\
        https://github.com/sfztools/sfizz.git
    cmake -S sfizz -B sfizz/made -DCMAKE_BUILD_TYPE=Release -DSFIZZ_JACK=OFF -DSFIZZ_RENDER=ON \\
        -DSFIZZ_SHARED=OFF -DPLUGIN_LV2=OFF -DPLUGIN_VST3=OFF -DCMAKE_POLICY_VERSION_MINIMUM=3.5
    cmake --build sfizz/made -j4
    mkdir -p "{cache()}"
    cp "$(find sfizz/made -name sfizz_render -type f)" "{cache()}/sfizz_render"
  (The site's build is commit {SFIZZ_COMMIT}.)"""


def musescore_steps() -> str:
    if sys.platform == "darwin":
        return f"""MuseScore Studio {MUSESCORE_VERSION}: https://musescore.org/en/download (older versions:
  https://github.com/musescore/MuseScore/releases/tag/v{MUSESCORE_VERSION}). Install it into /Applications."""
    if sys.platform.startswith("linux") and platform.machine() in ("x86_64", "AMD64"):
        target = cache() / "musescore"
        return f"""MuseScore Studio {MUSESCORE_VERSION}, the AppImage that the site uses, unpacked (no FUSE needed):
    cd "{cache()}"
    curl -fsSL -O https://github.com/musescore/MuseScore/releases/download/v{MUSESCORE_VERSION}/{APPIMAGE}
    echo "{APPIMAGE_SHA256}  {APPIMAGE}" | sha256sum -c
    chmod +x {APPIMAGE} && ./{APPIMAGE} --appimage-extract >/dev/null
    mv squashfs-root "{target}" && rm {APPIMAGE}
  Without a screen it also needs Xvfb (sudo apt-get install xvfb); this tool starts it by itself."""
    return f"""MuseScore Studio {MUSESCORE_VERSION}: https://musescore.org/en/download, then give its program with
  --musescore. Not tried on this system; Linux (or WSL on Windows) is the tested way."""


def ffmpeg_steps() -> str:
    how = ("brew install ffmpeg" if sys.platform == "darwin" else
           "sudo apt-get install ffmpeg" if sys.platform.startswith("linux") else "")
    return f"ffmpeg (makes the MP3 with LAME): {how + '   or ' if how else ''}https://ffmpeg.org/download.html"
