# Suzu Transcribe Engine

Makes the MP3 of a MusicXML score, played by a recorded orchestra.

Used by [Suzu Transcribe](https://transcribe.usesuzu.com), which turns a song into sheet music for every instrument. Export a song's MusicXML from the site, run one command, and get the same MP3 as the site.

![The home page of Suzu Transcribe](docs/home.png)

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

## Get a song's MusicXML

1. On [Suzu Transcribe](https://transcribe.usesuzu.com), open the song's score.

   ![A song's score page, with the orchestra's stage on the left](docs/score.png)

2. Click **Export**, then **MusicXML**. The file goes to your downloads.

   ![The Export menu, with MusicXML third](docs/export.png)

## Make the MP3

```
uv run suzu-transcribe-engine song.musicxml -o song.mp3
```

- `--wav song.wav` also writes the sound before the MP3 step.
- `--musescore-only` uses MuseScore's own sounds for every instrument. It needs no sfizz and no recordings, but it is not the site's usual sound.
- `--musescore`, `--sfizz` and `--samples` give a program or folder that is not found by itself.

## Sound settings

The values the engine uses for every MP3, as they are in the code (`src/suzu_transcribe_engine/`). The natural-playing values are in `data/config.json`, so they can be changed without touching the code.

### Hall (reverb)

The reverb is a computed concert hall, not a recording of a real hall (`orchestra/hall.py`). The first echoes are worked out from the walls of a box room, so each seat on the stage sounds from its own place; the rest is a tail of noise that dies away faster in the high notes.

| Setting | Value |
|---|---|
| Room size (width × length × height) | 24 × 46 × 16 m |
| Listener | 9 m in front of the stage, 3.5 m high, in the middle |
| Sound kept at each wall bounce | 78 % |
| Early echoes | the first 100 ms, level factor 0.55, softer with each bounce and with distance |
| Reverb time (to fall by 60 dB) | 2.3 s at 125 Hz, 2.2 s at 250 Hz, 2 s at 500 Hz, 1.9 s at 1 kHz, 1.6 s at 2 kHz, 1.2 s at 4 kHz, 0.7 s at 8 kHz |
| Length of the reverb tail | 2.6 s |
| Reverb level | -5.5 dB against the direct sound, 0.2 dB more for each metre a player sits further back |
| Stereo width kept from each recording | 40 % |

### Natural playing

Rules that read only the score, never chance (`data/config.json`, `orchestra/human.py`). The phrase rules follow the KTH rule system (Friberg, Bresin and Sundberg 2006). Each rule has a strength: phrases 1, solo strings 1, melody ahead 1 (0 turns a rule off).

| Setting | Value |
|---|---|
| Where a phrase ends | at a rest of 0.5 quarter note or more; at a note of 2 quarter notes or more, once the phrase is 4 quarter notes long; at the end of a slur, once the phrase is 8 quarter notes long |
| Shortest phrase that gets a swell | 2 quarter notes |
| Swell of a phrase | 3 dB from its ends to its loudest point, at 60 % of the phrase; the phrase's mean loudness stays the same |
| Swell where the score has its own crescendo or diminuendo | × 0.5 (when over 33 % of the phrase has one) |
| High notes louder, low notes softer | 2 dB per octave away from the phrase's middle note, at most 1.2 dB |
| Breath at a phrase end with no rest after it | last note 12 % shorter, at most 100 ms |
| Melody ahead of the beat | 20 ms (half before the beat for the melody, half after for the others) |
| Solo player under each string section | -10 dB against the section |

### Notes

How each note is played (`orchestra/player.py`, `orchestra/notes.py`).

| Setting | Value |
|---|---|
| Accent / strong accent | 3 / 4.5 dB louder |
| Change from one dynamic marking to the next | over 0.06 quarter note |
| Slurred notes overlap | 60 ms, so the recording slides into the next note |
| Grace note / one note of a trill | 90 / 75 ms |
| Arpeggio (rolled chord), from one note to the next | 45 ms |
| Tremolo played as repeated strokes (instruments with no tremolo recording) | one stroke each 85 ms |
| Players who share a recording are detuned by | 0, 4, -4, 7 cents |
| Loudness differences between recordings of one instrument taken away | 70 % |
| Wavering inside a held note taken away | 60 %, at most 6 dB |
| A note rings on after its key is let go | up to 4 s |

### Mix and MP3

| Setting | Value |
|---|---|
| Sample rate | 44,100 Hz |
| Low cut (rumble of the recordings) | below 28 Hz |
| Silence after the last bar | 3 s, the last 0.5 s faded out |
| MP3 | 192 kbit/s, loudest moment at -1 dB |

### Seats and levels

Where each instrument sits on the stage and how loud it is against the others (`data/orchestra/instruments.json`). Across: metres from the middle, minus is left as you listen. Back: metres behind the front of the stage. Level: dB against the first violins. Step: dB from one dynamic marking to the next (p to mp, mp to mf).

<details>
<summary>All 45 instruments</summary>

| Instrument | Across (m) | Back (m) | Level (dB) | Step (dB) |
|---|---|---|---|---|
| Violin I | -6 | 2 | 0 | 4 |
| Violin II | -3 | 4 | -1.5 | 4 |
| Viola | 3 | 4 | -2 | 4 |
| Violoncello | 6 | 2 | -1 | 4 |
| Double Bass | 9 | 4 | -2 | 4 |
| Solo Violin | -1.5 | 0 | -1 | 3.5 |
| Solo Violoncello | 1.5 | 0 | -1 | 3.5 |
| Piccolo | -2.5 | 7 | -5 | 3.5 |
| Flute | -1.5 | 7 | -4 | 3.5 |
| Alto Flute | -3 | 7 | -5 | 3.5 |
| Oboe | 1.5 | 7 | -4 | 3.5 |
| English Horn | 2.5 | 7 | -4 | 3.5 |
| Clarinet in Bb | -1.5 | 9 | -4 | 3.5 |
| Bass Clarinet | -3 | 9 | -5 | 3.5 |
| Bassoon | 1.5 | 9 | -4 | 3.5 |
| Contrabassoon | 3 | 9 | -5 | 3.5 |
| Horn in F | -5 | 10 | -4 | 4.5 |
| Trumpet in Bb | 2 | 11 | -2 | 4.5 |
| Trombone | 4.5 | 11 | -2.5 | 4.5 |
| Bass Trombone | 6 | 11 | -2.5 | 4.5 |
| Tuba | 7 | 11 | -2.5 | 4.5 |
| Timpani | 1 | 13 | -1 | 4.5 |
| Glockenspiel | -5 | 13 | -7 | 4 |
| Xylophone | -4 | 13 | -5 | 4 |
| Vibraphone | -6 | 12 | -6 | 4 |
| Marimba | -5 | 12 | -5 | 4 |
| Tubular Bells | -3 | 13 | -5 | 4 |
| Crotales | -4 | 13 | -8 | 4 |
| Harp | -8 | 6 | -4 | 4 |
| Piano | -7 | 8 | -3 | 4 |
| Celesta | -7 | 7 | -7 | 4 |
| Organ | 0 | 14 | -2 | 3 |
| Soprano | -5 | 14 | -2 | 4 |
| Alto | -2 | 14 | -2 | 4 |
| Tenor | 2 | 14 | -2 | 4 |
| Bass | 5 | 14 | -2 | 4 |
| Snare Drum | -1 | 13 | -3 | 4.5 |
| Bass Drum | -2 | 13 | -1 | 4.5 |
| Cymbals | 0 | 13 | -1 | 4.5 |
| Suspended Cymbal | 0 | 13 | -5 | 4.5 |
| Tam-tam | 3 | 13 | -2 | 4.5 |
| Triangle | 2 | 13 | -9 | 4.5 |
| Tambourine | 2 | 13 | -6 | 4.5 |
| Wind Chimes | -6 | 13 | -8 | 4.5 |
| Shaker | 3 | 13 | -9 | 4.5 |

</details>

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
