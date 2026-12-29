import shutil, subprocess
import pytest
import serato, tagcore as tc

@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg needed")
def test_colour_on_file_without_serato_data(tmp_path):
    p = str(tmp_path / "a.mp3")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=1", p], check=True)
    assert serato.can_set_color(p)[0] and not serato.can_rename(p)[0]
    t = tc.load(p); t.cue_renames["color"] = "99ff99"; tc.save(t)
    assert serato.read(p).track_color.lower() == "#99ff99" and serato.can_rename(p)[0]
