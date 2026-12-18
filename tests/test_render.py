"""The MP3 step, with a pretend MuseScore and a pretend orchestra: shell scripts."""
import os

import pytest

from suzu_transcribe_engine import cli, render, tools

SCORE = """<?xml version="1.0"?><score-partwise><part id="P1"><measure number="1"><note><rest/><duration>4</duration>
<notations><fermata/></notations></note></measure></part></score-partwise>"""
# it makes a sound that is too loud (+8 dB)
WORKS = """case "$2" in
*.wav) ffmpeg -v error -f lavfi -i "sine=duration=2,volume=26dB:precision=double" -c:a pcm_f32le "$2";;
*) cat "$3" > "$2";; esac"""
PLAYS = 'cp "$4" "{given}"; ffmpeg -v error -f lavfi -i "sine=duration=3" -c:a pcm_f32le "$6"'


def program(path, script):
    path.write_text(f"#!/bin/sh\n{script}\n")
    path.chmod(0o755)
    return str(path)


@pytest.fixture
def score(tmp_path):
    path = tmp_path / "score.musicxml"
    path.write_text(SCORE)
    return path


def comment(mp3):
    return render._ffmpeg("-i", str(mp3), "-f", "null", "-")


def test_musescore_alone_sets_the_loudness_and_gives_no_credit(score, tmp_path):
    musescore = program(tmp_path / "musescore", WORKS)
    assert render.make_sound(score, tmp_path / "out/a.mp3", musescore, None, None, tmp_path / "a.wav", True) == "musescore"
    assert render._peak_db(tmp_path / "out/a.mp3") == pytest.approx(-1, abs=0.4)
    assert render._peak_db(tmp_path / "a.wav") == pytest.approx(8, abs=0.1), "the WAV is the sound before the MP3"
    assert "Mattias Westlund" not in comment(tmp_path / "out/a.mp3")
    assert [path.name for path in (tmp_path / "out").iterdir()] == ["a.mp3"], "no work files are left"


def test_the_orchestra_plays_without_fermatas_and_is_credited(score, tmp_path, monkeypatch):
    # python -m suzu_transcribe_engine.orchestra --score S --wav W ...: $4 is the score, $6 the WAV
    monkeypatch.setattr(render.sys, "executable", program(tmp_path / "python", PLAYS.format(given=tmp_path / "given")))
    found = render.make_sound(score, tmp_path / "a.mp3", "/nowhere", tmp_path, tmp_path / "sfizz")
    assert found == "orchestra" and "fermata" not in (tmp_path / "given").read_text()
    assert "Mattias Westlund" in comment(tmp_path / "a.mp3")


def test_an_orchestra_that_fails_is_an_error_and_not_a_quiet_change_of_sound(score, tmp_path, monkeypatch):
    monkeypatch.setattr(render.sys, "executable", program(tmp_path / "python", "echo broken >&2; exit 3"))
    with pytest.raises(RuntimeError, match="broken"):
        render.make_sound(score, tmp_path / "a.mp3", program(tmp_path / "musescore", WORKS), tmp_path, tmp_path)
    assert not (tmp_path / "a.mp3").exists()


def test_a_file_that_is_no_score_is_refused(tmp_path, capsys):
    (tmp_path / "x.musicxml").write_text("<html/>")
    with pytest.raises(SystemExit) as ended:
        cli.main([str(tmp_path / "x.musicxml"), "-o", str(tmp_path / "x.mp3"), "--musescore-only", "--musescore",
                  program(tmp_path / "musescore", WORKS)])
    assert ended.value.code == 1 and "not a MusicXML score" in capsys.readouterr().err


def test_linux_gets_a_screen_that_ends_again(tmp_path, monkeypatch):
    monkeypatch.setattr(render.sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    program(tmp_path / "Xvfb", f'echo $$ > "{tmp_path}/pid"; echo 7 >&$2; exec sleep 60')
    with render.screen() as environment:
        assert environment == {"DISPLAY": ":7"}
    pid = int((tmp_path / "pid").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_only_the_recordings_that_are_played_are_downloaded(tmp_path, monkeypatch):
    used = set()
    for info in tools.instruments().values():
        for patch in [*info["patches"].values(), *info.get("solo", {"patches": {}})["patches"].values()]:
            for single in patch.split("+"):
                file = tmp_path / single.split("@")[0]
                file.parent.mkdir(parents=True, exist_ok=True)
                name = file.stem.replace(" ", "_")
                file.write_text(f"<region> sample=Samples/{name}/a.wav lokey=c4 hikey=c5")
                used.add(str((file.parent / "Samples" / name / "a.wav").relative_to(tmp_path)))
    known = sorted(used) + ["Samples/Horns/a.wav", "Samples/unused/b.wav"]
    assert tools.used_files(tmp_path, known) == sorted(used)
    with pytest.raises(RuntimeError, match="not in the recordings"):
        tools.used_files(tmp_path, sorted(used)[1:])
