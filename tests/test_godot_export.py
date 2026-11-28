"""Tests de l'export Windows et du prototype 2.5D à la manette."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.tools.godot_tool import GODOT_EXE, GDSCRIPT_TEMPLATE, export_godot_windows


def test_gamepad_mapping_in_template():
    for token in (
        "InputEventJoypadMotion",
        "InputEventJoypadButton",
        "_add_button(\"jump\", 0)",
        "_add_button(\"dash\", 2)",
        "_add_button(\"blast\", 3)",
        "_add_button(\"restart\", 6)",
        "Input.get_connected_joypads",
    ):
        assert token in GDSCRIPT_TEMPLATE


def test_export_windows_single_exe(tmp_path: Path):
    if not GODOT_EXE.exists():
        pytest.skip("Godot non installé dans tools/godot.exe")
    (tmp_path / "project.godot").write_text(
        '[application]\nconfig/name="ExportTest"\nrun/main_scene="res://main.tscn"\n',
        encoding="utf-8",
        newline="\n",
    )
    (tmp_path / "main.tscn").write_text(
        '[gd_scene load_steps=1 format=3]\n\n[node name="Main" type="Node2D"]\n',
        encoding="utf-8",
        newline="\n",
    )
    exe = tmp_path / "ExportTest.exe"
    out = export_godot_windows.invoke({"project_dir": str(tmp_path), "exe_path": str(exe)})
    assert "EXE exporté" in out
    assert exe.exists() and exe.stat().st_size > 50_000_000
    assert not (tmp_path / "ExportTest.pck").exists()  # PCK intégré
