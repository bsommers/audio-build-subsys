"""P1, P2, P5, P6, G4: output path resolution and atomic writes."""

import os

import pytest

from audio_build.core.paths import OutputRoot, atomic_write, sidecar_path
from audio_build.errors import FileExists, ValidationError


def test_p1_relative_path_resolves_inside_root_and_creates_parent(tmp_path):
    out = OutputRoot(tmp_path).resolve("music/a.wav", "wav")
    assert out == tmp_path.resolve() / "music" / "a.wav"
    assert out.parent.is_dir()
    assert not out.exists()


@pytest.mark.parametrize(
    ("given", "fmt", "name"),
    [("a.wav", "ogg", "a.ogg"), ("a", "wav", "a.wav"), ("a.MP3", "flac", "a.flac")],
)
def test_p2_suffix_forced_to_fmt(tmp_path, given, fmt, name):
    assert OutputRoot(tmp_path).resolve(given, fmt).name == name


def test_p5_existing_file_needs_overwrite(tmp_path):
    (tmp_path / "a.wav").write_bytes(b"old")
    root = OutputRoot(tmp_path)
    with pytest.raises(FileExists):
        root.resolve("a.wav", "wav")
    assert root.resolve("a.wav", "wav", overwrite=True) == tmp_path.resolve() / "a.wav"


@pytest.mark.parametrize("bad", ["", "   ", ".", "a\x00b", "x" * 300, "music/", "é" * 150])
def test_p6_invalid_paths(tmp_path, bad):
    with pytest.raises(ValidationError):
        OutputRoot(tmp_path).resolve(bad, "wav")


def test_directory_at_target_is_rejected(tmp_path):
    (tmp_path / "a.wav").mkdir()
    with pytest.raises(ValidationError):
        OutputRoot(tmp_path).resolve("a.wav", "wav", overwrite=True)


def test_file_as_parent_is_rejected(tmp_path):
    (tmp_path / "music").write_bytes(b"x")
    with pytest.raises(ValidationError):
        OutputRoot(tmp_path).resolve("music/a.wav", "wav")


def test_sidecar_path(tmp_path):
    assert sidecar_path(tmp_path / "a.wav") == tmp_path / "a.wav.audio.json"


def test_atomic_write_respects_overwrite(tmp_path):
    target = tmp_path / "a.wav"
    atomic_write(target, b"one")
    with pytest.raises(FileExists):
        atomic_write(target, b"two")
    assert target.read_bytes() == b"one"
    atomic_write(target, b"two", overwrite=True)
    assert target.read_bytes() == b"two"
    assert list(tmp_path.iterdir()) == [target]


def test_atomic_write_uses_umask_permissions(tmp_path):
    reference = tmp_path / "ref"
    reference.write_bytes(b"")
    atomic_write(tmp_path / "a.wav", b"x")
    assert os.stat(tmp_path / "a.wav").st_mode == os.stat(reference).st_mode


@pytest.mark.parametrize("overwrite", [False, True])
def test_g4_crash_mid_write_leaves_nothing_new(tmp_path, monkeypatch, overwrite):
    target = tmp_path / "a.wav"
    if overwrite:
        target.write_bytes(b"old")

    def boom(fd):
        raise OSError("disk gone")

    monkeypatch.setattr(os, "fsync", boom)
    with pytest.raises(OSError):
        atomic_write(target, b"new", overwrite=overwrite)
    assert list(tmp_path.iterdir()) == ([target] if overwrite else [])
    if overwrite:
        assert target.read_bytes() == b"old"
