"""Tests des outils qui comblent les limites restantes."""
from __future__ import annotations

import struct
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image

from src.safety.asset_policy import audit_assets, check_asset_source
from src.tools.blender_tool import heightmap_to_model
from src.tools.image_tool import generate_image_local
from src.tools.ps1_tool import tim_to_png, xa_to_wav


def _make_tim(w: int = 4, h: int = 4) -> bytes:
    flag = 0x20  # 4 bits + CLUT
    clut_len = 8 + 16 * 2
    clut = struct.pack("<IHHHH", clut_len, 0, 0, 16, 1)
    for i in range(16):
        clut += struct.pack("<H", i)  # palette simple
    pix_len = 8 + (w * h) // 2
    pix = struct.pack("<IHHHH", pix_len, 0, 0, w // 4, h)
    pix += bytes(range(8))
    return struct.pack("<HHI", 0x10, 2, flag) + clut + pix


def test_tim_to_png(tmp_path):
    src = tmp_path / "sprite.tim"
    src.write_bytes(_make_tim())
    out = tim_to_png.invoke({"tim_path": str(src), "output_path": str(tmp_path / "sprite.png")})
    assert "converti" in out
    with Image.open(tmp_path / "sprite.png") as im:
        assert im.size == (4, 4)


def test_xa_to_wav(tmp_path):
    src = tmp_path / "voice.xa"
    sub = bytes([1, 0, 0x24, 0x00]) * 2
    group = bytes(128)
    sector = sub + group * 18
    sector += bytes(2336 - len(sector))
    src.write_bytes(sector * 2)
    out = xa_to_wav.invoke({"xa_path": str(src), "output_path": str(tmp_path / "voice.wav")})
    assert "XA décodé" in out
    with wave.open(str(tmp_path / "voice.wav")) as w:
        assert w.getframerate() == 37800
        assert w.getnchannels() == 1
        assert w.getnframes() > 0


def test_local_image_fallback(tmp_path):
    out = generate_image_local.invoke({"kind": "skybox", "output_path": str(tmp_path / "sky.png"), "width": 128, "height": 128})
    assert "créé" in out
    assert (tmp_path / "sky.png").exists()


def test_legal_guard(tmp_path):
    game = tmp_path / "monjeu"
    game.mkdir()
    (game / "main.gd").write_text('var t = load("res://reference/ACE2.DAT")\n', encoding="utf-8")
    # Prototype local : autorisé avec avertissement, jeu jouable pour le test visuel.
    dev = audit_assets.invoke({"project_dir": str(game)})
    assert "PROTOTYPE LOCAL AUTORISÉ" in dev and "ACE2.DAT" in dev
    assert (game / "ASSET_NOTICE.md").exists()
    ok = check_asset_source.invoke({"source_path": str(game / "reference" / "ACE2.DAT"), "project_dir": str(game)})
    assert "PROTOTYPE LOCAL" in ok
    # Distribution : blocage explicite.
    strict = audit_assets.invoke({"project_dir": str(game), "strict": True})
    assert "AUDIT STRICTE" in strict
    blocked = check_asset_source.invoke({
        "source_path": str(game / "reference" / "ACE2.DAT"), "project_dir": str(game), "strict": True,
    })
    assert "BLOQUÉ" in blocked
    (game / "main.gd").write_text('var t = load("res://models/avion.glb")\n', encoding="utf-8")
    assert "Audit OK" in audit_assets.invoke({"project_dir": str(game)})


def test_heightmap_to_model(tmp_path):
    img = tmp_path / "height.png"
    Image.fromarray(
        __import__("numpy").full((32, 32), 128, dtype="uint8"), "L"
    ).save(img)
    out = heightmap_to_model.invoke({
        "image_path": str(img), "output_dir": str(tmp_path / "models"),
        "name": "relief", "subdiv": 8, "height": 1.0, "size": 5.0,
    })
    assert "Relief 3D créé" in out
    assert (tmp_path / "models" / "relief.glb").exists()
