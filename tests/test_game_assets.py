"""Tests des outils de création d'assets (sans réseau, sans LLM)."""
from __future__ import annotations

import struct
import wave
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.tools.audio_tool import generate_sound, list_sound_presets
from src.tools.blender_tool import create_3d_model, list_blender_kinds
from src.tools.game_knowledge import GODOT_3D_PLAYBOOK
from src.tools.ps1_tool import inspect_pbp
from src.tools.texture_tool import generate_texture, list_texture_presets


def test_presets():
    assert "jet" in list_blender_kinds.invoke({})
    assert "metal" in list_texture_presets.invoke({})
    assert "jet_engine" in list_sound_presets.invoke({})
    assert "PBR" in GODOT_3D_PLAYBOOK


def test_generate_texture(tmp_path):
    result = generate_texture.invoke({"material": "metal", "output_dir": str(tmp_path), "name": "m", "size": 64})
    assert "générées" in result
    for suffix in ("albedo", "normal", "roughness", "metallic"):
        assert (tmp_path / f"m_{suffix}.png").exists()


def test_generate_sound(tmp_path):
    result = generate_sound.invoke({"kind": "beep", "output_dir": str(tmp_path), "name": "b", "duration": 0.2})
    assert "généré" in result
    with wave.open(str(tmp_path / "b.wav")) as w:
        assert w.getframerate() == 22050


def test_inspect_pbp(tmp_path):
    p = tmp_path / "fake.pbp"
    offsets = (0x28, 0x3D8, 0x1F50, 0x1F50, 0x20AA, 0x2326, 0x2326, 0x10000)
    with p.open("wb") as f:
        f.write(b"\x00PBP" + struct.pack("<I", 0x10000) + struct.pack("<8I", *offsets))
        f.write(b"\x00" * (0x10000 - 40))
        f.write(b"PSISOIMG0000")
    out = inspect_pbp.invoke({"pbp_path": str(p)})
    assert "PSISOIMG0000" in out
    assert "Version:" in out and "Offsets:" in out


def test_create_3d_model(tmp_path):
    out = create_3d_model.invoke({"kind": "cube", "output_dir": str(tmp_path), "name": "test_cube"})
    assert "Modèle créé" in out or "BLENDER_MODEL_OK" in out
    assert (tmp_path / "test_cube.glb").exists()
    assert (tmp_path / "test_cube.blend").exists()
