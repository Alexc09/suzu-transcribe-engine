# Suzu Transcribe Engine

Makes the MP3 of a MusicXML score with the same orchestra sound as the transcription site. Export the MusicXML from the site, run one command, and get the site's MP3.

## What it does

- Reads the MusicXML score (one part per instrument).
- Plays each part with recorded instruments: Sonatina Symphonic Orchestra, through the sampler sfizz.
- Adds natural playing by rules from the score alone: phrases that swell and breathe, the melody a little ahead, and a solo player under each string section.
- Places every instrument on a stage in a computed concert hall (no recording of a real hall).
- Lets MuseScore play the instruments that the orchestra does not have (guitars, drum set, synthesizer, solo voice, tom-toms).
- Writes an MP3 at 192 kbit/s whose loudest moment is at -1 dB, with the credit for the recordings in the file.

## Install

1. Python 3.12 or newer and [uv](https://docs.astral.sh/uv/).
2. In this folder: `uv sync`
3. `uv run suzu-transcribe-engine setup`

`setup` downloads the recordings into a cache folder and checks for sfizz, MuseScore and ffmpeg. For each one that is missing, it prints the exact steps for your system. The cache folder is `~/Library/Caches/suzu-transcribe-engine` on macOS and `~/.cache/suzu-transcribe-engine` on Linux; set `SUZU_ENGINE_CACHE` to use another one.

## Make the MP3

```
uv run suzu-transcribe-engine song.musicxml -o song.mp3
```

- `--wav song.wav` also writes the sound before the MP3 step.
- `--musescore-only` uses MuseScore's own sounds for every instrument. It needs no sfizz and no recordings, but it is not the site's usual sound.
- `--musescore`, `--sfizz` and `--samples` give a program or folder that is not found by itself.

## What it uses

| What | Version | Where to get it | Licence |
|---|---|---|---|
| [Sonatina Symphonic Orchestra](https://github.com/peastman/sso) by Mattias Westlund and others | commit `64a66eda18c5cc1039a56c902d0555df56742300` | `setup` downloads it from GitHub (only the files used) | [CC Sampling Plus 1.0](https://creativecommons.org/licenses/sampling+/1.0/) |
| [sfizz](https://sfz.tools/sfizz/) (plays the recordings) | 1.2.3 | built from [the source](https://github.com/sfztools/sfizz); `setup` prints the steps | BSD 2-Clause |
| [MuseScore Studio](https://musescore.org/en/download) | 4.7.8 | macOS: the installer. Linux: the [AppImage](https://github.com/musescore/MuseScore/releases/tag/v4.7.8); `setup` prints the steps | GPL 3 |
| [FFmpeg](https://ffmpeg.org/download.html) with LAME (makes the MP3) | any recent | Homebrew, apt or ffmpeg.org | LGPL / GPL |
| NumPy, SciPy | 2.5.5, 1.18.1 | installed by `uv sync` | BSD 3-Clause |

The recordings are not part of this repository. The orchestra's organ is the St. Stephen's pipe organ, recorded by Nicholas Appleton (same licence); its piano and celesta are in the public domain. The `Samples/Horns` folder of Sonatina, which has another licence, is not used. The CC Sampling Plus licence does not allow the samples in advertising.

## Credit

Each MP3 that uses the orchestra carries this line, as the licence of the recordings asks. Keep it when you share the sound:

> Uses samples of Sonatina Symphonic Orchestra by Mattias Westlund and others (organ: Nicholas Appleton), CC Sampling Plus 1.0, https://creativecommons.org/licenses/sampling+/1.0/

## Getting the same file as the site

- The site runs on Ubuntu Linux with MuseScore 4.7.8 (the AppImage), sfizz 1.2.3 built from source, the Sonatina commit above, NumPy 2.5.5 and SciPy 1.18.1. Use the same versions for the same sound.
- Another MuseScore version changes the instruments that MuseScore plays, and so the loudness of the whole.
- Another FFmpeg or LAME version can change the MP3 bytes, though not how it sounds.
- On another system (macOS, another processor) the numbers can differ in their last bits, because compilers and maths libraries round differently. You will not hear the difference.
- The instruments are added up in the order in which they finish, which can change from run to run. So two runs of the same score, here or on the site, can differ in the last bits (by less than a millionth of the loudest moment). The MP3 files are then not byte for byte the same, but they sound the same.
- The score must be MusicXML as the site writes it: every bar written out, no repeat signs.

## Licence

The code is under the MIT licence (see `LICENSE`). The instrument recordings and programs it uses keep their own licences, listed above.
