"""P3, P4, P7: nothing escapes the output root (G4, D3)."""

import tempfile
from pathlib import Path

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from audio_build.core.paths import OutputRoot, atomic_write
from audio_build.errors import AudioBuildError, PathEscape


@pytest.mark.parametrize("bad", ["../x", "/etc/x", "~/x", "a/../../x", "a/../x", ".."])
def test_p3_escaping_paths(tmp_path, bad):
    with pytest.raises(PathEscape):
        OutputRoot(tmp_path / "root").resolve(bad, "wav")


def test_p4_symlinked_dir_escaping_root(tmp_path):
    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (root / "link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(PathEscape):
        OutputRoot(root).resolve("link/sub/a.wav", "wav")
    assert list(outside.iterdir()) == []


def test_p4_dangling_file_symlink_escaping_root(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.wav").symlink_to(tmp_path / "victim")
    with pytest.raises(PathEscape):
        OutputRoot(root).resolve("a.wav", "wav", overwrite=True)


def test_atomic_write_replaces_a_symlink_instead_of_following_it(tmp_path):
    victim = tmp_path / "victim"
    victim.write_bytes(b"keep")
    link = tmp_path / "a.wav"
    link.symlink_to(victim)
    atomic_write(link, b"new", overwrite=True)
    assert victim.read_bytes() == b"keep"
    assert not link.is_symlink()


@settings(max_examples=300, deadline=None)
@given(st.lists(st.sampled_from(["..", ".", "~", "/", "a", " ", "\x00", ".wav"]) | st.text(
    max_size=8), max_size=8).map("/".join))
@example("a/./..")
@example("...")
def test_p7_random_paths_stay_inside_or_raise(rel):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve() / "root"
        try:
            out = OutputRoot(root).resolve(rel, "wav")
        except AudioBuildError:
            return
        assert out.is_relative_to(root)
        assert out != root
        assert out.suffix == ".wav" or out.name == ".wav"
