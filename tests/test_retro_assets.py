"""Tests des outils ROM SNES -> sprites HD (sans ROM commerciale, sans réseau)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.tools.snes_tool import extract_snes_sprites, extract_snes_tiles, inspect_snes_rom
from src.tools.upscale_tool import EXE_PATH, list_upscale_models, upscale_image


def _encode_tile(indices: list[int]) -> bytes:
    out = bytearray(32)
    for y in range(8):
        for x in range(8):
            i = indices[y * 8 + x]
            bit = 7 - x
            for plane in range(4):
                if i & (1 << plane):
                    pos = 2 * y + plane if plane < 2 else 16 + 2 * y + (plane - 2)
                    out[pos] |= 1 << bit
    return bytes(out)


@pytest.fixture
def fake_rom(tmp_path: Path) -> Path:
    data = bytearray(0x10000)
    data[0x7FC0:0x7FC8] = b"TEST ROM"
    colors = [0x0000, 0x001F, 0x03E0, 0x7C00, 0x7FFF, 0x0421, 0x7C1F, 0x03FF,
              0x0010, 0x0400, 0x7C00, 0x4210, 0x001F, 0x03E0, 0x7FFF, 0x0001]
    for i, c in enumerate(colors):
        data[0x100 + 2 * i:0x102 + 2 * i] = c.to_bytes(2, "little")
    tile = _encode_tile([0, 0, 1, 1, 0, 0, 2, 2] * 8)
    for i in range(8):
        data[0x200 + i * 32:0x220 + i * 32] = tile
    p = tmp_path / "test.sfc"
    p.write_bytes(data)
    return p


def test_inspect_snes_rom(fake_rom: Path):
    out = inspect_snes_rom.invoke({"rom_path": str(fake_rom)})
    assert "TEST ROM" in out and "LoROM" in out
    assert "Palettes" in out


def test_extract_snes_tiles(fake_rom: Path, tmp_path: Path):
    out = extract_snes_tiles.invoke({
        "rom_path": str(fake_rom),
        "output_path": str(tmp_path / "tiles.png"),
        "offset": "0x200", "count": 8, "palette_offset": "0x100",
    })
    assert "Tuiles SNES extraites" in out
    with Image.open(tmp_path / "tiles.png") as im:
        assert im.size == (128, 8)


def test_extract_snes_sprites(fake_rom: Path, tmp_path: Path):
    out = extract_snes_sprites.invoke({
        "rom_path": str(fake_rom), "output_dir": str(tmp_path / "sprites"), "limit": 4,
    })
    assert "spritesheets exportées" in out or "Aucune banque" not in out
    assert (tmp_path / "sprites" / "palette.png").exists()


def test_upscale_local(tmp_path: Path):
    assert "Real-ESRGAN" in list_upscale_models.invoke({})
    if not EXE_PATH.exists():
        pytest.skip("binaire Real-ESRGAN non installé (téléchargement automatique à la 1re utilisation)")
    src = tmp_path / "small.png"
    Image.new("RGBA", (32, 16), (120, 40, 200, 255)).save(src)
    out = upscale_image.invoke({
        "input_path": str(src), "output_path": str(tmp_path / "big.png"), "scale": 4,
    })
    assert "upscalée" in out
    with Image.open(tmp_path / "big.png") as im:
        assert im.size == (128, 64)
