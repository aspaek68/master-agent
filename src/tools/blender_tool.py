"""Outils Blender : génération de modèles 3D (.blend + .glb) en arrière-plan."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

from langchain_core.tools import tool

from config.settings import settings

BLENDER_EXE = Path(os.getenv("BLENDER_PATH", settings.blender_path))

BLENDER_KINDS = {
    "jet": "Avion de chasse (fuselage, ailes, dérive, canopy, réacteurs)",
    "plane": "Avion léger",
    "missile": "Missile avec ailettes",
    "car": "Voiture",
    "tank": "Char simplifié",
    "building": "Bâtiment modulaire",
    "tree": "Arbre",
    "rock": "Rocher",
    "crate": "Caisse",
    "terrain": "Terrain procédural (heightmap)",
    "cube": "Cube",
    "sphere": "Sphère",
    "cylinder": "Cylindre",
    "cone": "Cône",
}

# Script Blender exécuté en mode background. Les arguments arrivent via un fichier JSON.
_BLENDER_SCRIPT = r'''
import bpy, json, math, sys, random
from mathutils import Vector

args_path = sys.argv[sys.argv.index("--") + 1]
with open(args_path, "r", encoding="utf-8") as f:
    A = json.load(f)

kind = A["kind"]
rng = random.Random(A.get("seed", 0))
color = tuple(A.get("color", [0.55, 0.6, 0.68]))
out_glb = A["glb"]
out_blend = A["blend"]

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)


def material(name, col, metallic=0.0, roughness=0.5):
    m = bpy.data.materials.new(name)
    m.diffuse_color = (*col, 1.0)
    m.use_nodes = True
    p = m.node_tree.nodes.get("Principled BSDF")
    p.inputs["Base Color"].default_value = (*col, 1.0)
    p.inputs["Metallic"].default_value = metallic
    p.inputs["Roughness"].default_value = roughness
    return m


MAT = material("M_" + kind, color, 0.65, 0.38)
DARK = material("M_dark", tuple(c * 0.45 for c in color), 0.7, 0.35)
GLASS = material("M_glass", (0.12, 0.28, 0.42), 0.2, 0.12)


def box(name, loc, scale, mat=MAT, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc, rotation=rot)
    o = bpy.context.object
    o.name = name
    o.scale = scale
    o.data.materials.append(mat)
    return o


def cyl(name, loc, radius, depth, mat=MAT, rot=(0, 0, 0), vertices=24):
    bpy.ops.mesh.primitive_cylinder_add(vertices=vertices, radius=radius, depth=depth, location=loc, rotation=rot)
    o = bpy.context.object
    o.name = name
    o.data.materials.append(mat)
    return o


def cone(name, loc, radius1, radius2, depth, mat=MAT, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cone_add(vertices=24, radius1=radius1, radius2=radius2, depth=depth, location=loc, rotation=rot)
    o = bpy.context.object
    o.name = name
    o.data.materials.append(mat)
    return o


def ball(name, loc, scale, mat=MAT):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12, radius=1, location=loc)
    o = bpy.context.object
    o.name = name
    o.scale = scale
    o.data.materials.append(mat)
    return o


PI2 = math.pi / 2

if kind == "jet":
    cyl("fuselage", (0, 0, 0), 0.34, 5.2, MAT, (PI2, 0, 0))
    cone("nose", (0, -3.0, 0), 0.34, 0.02, 1.2, MAT, (PI2, 0, 0))
    box("wing_L", (-1.7, 0.25, 0), (3.0, 1.15, 0.08), MAT, (0, 0, 0.08))
    box("wing_R", (1.7, 0.25, 0), (3.0, 1.15, 0.08), MAT, (0, 0, -0.08))
    box("tailplane_L", (-0.75, 2.25, 0.15), (1.2, 0.55, 0.06), DARK)
    box("tailplane_R", (0.75, 2.25, 0.15), (1.2, 0.55, 0.06), DARK)
    box("fin", (0, 2.2, 0.55), (0.06, 0.75, 0.9), DARK)
    ball("canopy", (0, -0.75, 0.32), (0.3, 0.85, 0.28), GLASS)
    for side in (-1, 1):
        cyl("engine_%s" % side, (side * 0.85, 1.25, -0.05), 0.26, 1.5, DARK, (PI2, 0, 0))
        cyl("nozzle_%s" % side, (side * 0.85, 2.0, -0.05), 0.22, 0.18, MAT, (PI2, 0, 0))

elif kind == "plane":
    cyl("fuselage", (0, 0, 0), 0.28, 4.2, MAT, (PI2, 0, 0))
    cone("nose", (0, -2.4, 0), 0.28, 0.04, 0.8, MAT, (PI2, 0, 0))
    box("wing_L", (-1.4, 0, 0), (2.6, 0.85, 0.07), MAT)
    box("wing_R", (1.4, 0, 0), (2.6, 0.85, 0.07), MAT)
    box("fin", (0, 1.8, 0.4), (0.05, 0.5, 0.65), DARK)
    ball("cockpit", (0, -0.7, 0.25), (0.25, 0.7, 0.22), GLASS)

elif kind == "missile":
    cyl("body", (0, 0, 0), 0.12, 2.2, MAT, (PI2, 0, 0))
    cone("tip", (0, -1.3, 0), 0.12, 0.01, 0.5, MAT, (PI2, 0, 0))
    for ang in (0, PI2, math.pi, 3 * PI2):
        box("fin", (0.16 * math.cos(ang), 1.0, 0.16 * math.sin(ang)), (0.28, 0.32, 0.025), DARK, (0, -ang, 0))

elif kind == "car":
    box("chassis", (0, 0, 0.55), (1.9, 4.2, 0.55), MAT)
    box("cabin", (0, -0.2, 1.1), (1.6, 2.1, 0.6), GLASS)
    for sx in (-1, 1):
        for sy in (-1, 1):
            cyl("wheel", (sx * 0.95, sy * 1.35, 0.35), 0.35, 0.22, DARK, (0, PI2, 0), 20)

elif kind == "tank":
    box("hull", (0, 0, 0.5), (2.2, 4.0, 0.7), MAT)
    box("turret", (0, -0.3, 1.15), (1.5, 1.8, 0.5), DARK)
    cyl("cannon", (0, -2.1, 1.15), 0.09, 2.4, MAT, (PI2, 0, 0), 16)
    for sx in (-1, 1):
        box("track", (sx * 1.1, 0, 0.3), (0.35, 4.2, 0.6), DARK)

elif kind == "building":
    w, d, h = A.get("size", [4, 4, 6])
    box("base", (0, 0, h / 2), (w, d, h), MAT)
    for i in range(1, int(h)):
        box("floor_%d" % i, (0, 0, i), (w + 0.08, d + 0.08, 0.06), DARK)

elif kind == "tree":
    cyl("trunk", (0, 0, 1.2), 0.18, 2.4, DARK, (0, 0, 0), 12)
    for i, (z, r) in enumerate([(2.6, 1.3), (3.6, 1.0), (4.5, 0.7)]):
        cone("crown_%d" % i, (0, 0, z), r, 0.02, 1.8, MAT)

elif kind == "rock":
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2, radius=1.0, location=(0, 0, 0.6))
    o = bpy.context.object
    o.name = "rock"
    for v in o.data.vertices:
        v.co *= 0.75 + rng.random() * 0.5
    o.data.materials.append(MAT)

elif kind == "crate":
    box("body", (0, 0, 0.5), (1, 1, 1), MAT)
    for z in (0.05, 0.95):
        box("rim", (0, 0, z), (1.05, 1.05, 0.06), DARK)

elif kind == "terrain":
    w, d, res = A.get("size", [40, 40, 40])
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=res, y_subdivisions=res, size=max(w, d))
    o = bpy.context.object
    o.name = "terrain"
    o.data.materials.append(MAT)
    for v in o.data.vertices:
        x, y = v.co.x, v.co.y
        v.co.z = 1.2 * math.sin(x * 0.15) * math.cos(y * 0.12) + 0.4 * math.sin(x * 0.45 + y * 0.3)

elif kind == "cube":
    box("cube", (0, 0, 0.5), (1, 1, 1), MAT)
elif kind == "sphere":
    ball("sphere", (0, 0, 0), (1, 1, 1), MAT)
elif kind == "cylinder":
    cyl("cylinder", (0, 0, 0.5), 0.5, 1, MAT)
elif kind == "cone":
    cone("cone", (0, 0, 0.5), 0.5, 0.0, 1, MAT)
else:
    raise ValueError("Unknown kind: " + kind)

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)

bpy.ops.wm.save_as_mainfile(filepath=out_blend)
bpy.ops.export_scene.gltf(filepath=out_glb, export_format="GLB", export_apply=True)
print("BLENDER_MODEL_OK", out_glb)
'''


def _find_blender() -> Path:
    if BLENDER_EXE.exists():
        return BLENDER_EXE
    for base in (Path(r"C:\Program Files\Blender Foundation"), Path(r"C:\Program Files (x86)\Blender Foundation")):
        if base.exists():
            exes = sorted(base.glob("*/blender.exe"))
            if exes:
                return exes[-1]
    return BLENDER_EXE


@tool
def list_blender_kinds() -> str:
    """Liste les types de modèles 3D que l'agent Blender peut générer."""
    return "\n".join(f"- {k}: {v}" for k, v in BLENDER_KINDS.items())


@tool
def run_blender_script(script: str, timeout: int = 300) -> str:
    """Exécute un script bpy dans Blender en mode headless (sortie stdout/stderr)."""
    exe = _find_blender()
    if not exe.exists():
        return f"Blender non trouvé ({exe}). Installez Blender ou définissez BLENDER_PATH."
    bad = ("subprocess", "os.system", "urllib.request", "socket.socket", "shutil.rmtree")
    if any(x in script for x in bad):
        return "Script refusé : opérations système/réseau/destructives interdites."
    with tempfile.TemporaryDirectory(prefix="ma_blender_") as td:
        sp = Path(td) / "script.py"
        sp.write_text(script, encoding="utf-8")
        try:
            r = subprocess.run(
                [str(exe), "--background", "--factory-startup", "--python", str(sp)],
                capture_output=True, text=True, timeout=timeout, cwd=td,
            )
        except subprocess.TimeoutExpired:
            return f"TIMEOUT ({timeout}s)"
        except Exception as e:
            return f"Erreur: {e}"
        out = (r.stdout or "") + (("\n[STDERR]\n" + r.stderr) if r.stderr else "")
        if r.returncode != 0:
            out += f"\n[EXIT {r.returncode}]"
        return out[-8000:] or "(aucune sortie)"


@tool
def create_3d_model(
    kind: str,
    output_dir: str,
    name: str = "model",
    color: list[float] | None = None,
    seed: int = 0,
    size: list[float] | None = None,
) -> str:
    """Génère un modèle 3D avec Blender et exporte .blend + .glb (importable dans Godot).

    Args:
        kind: jet, plane, missile, car, tank, building, tree, rock, crate, terrain, cube, sphere, cylinder, cone
        output_dir: dossier de sortie (ex: monjeu/models)
        name: nom de base des fichiers
        color: couleur RGB [0..1]
        seed: graine aléatoire (rocher, terrain)
        size: taille [largeur, profondeur, hauteur] pour building/terrain
    """
    if kind not in BLENDER_KINDS:
        return f"Type inconnu '{kind}'. Types: {', '.join(BLENDER_KINDS)}"
    exe = _find_blender()
    if not exe.exists():
        return f"Blender non trouvé ({exe}). Installez Blender ou définissez BLENDER_PATH."
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    args = {
        "kind": kind,
        "color": color or [0.55, 0.6, 0.68],
        "seed": seed,
        "size": size or [4, 4, 6],
        "glb": str((out / f"{name}.glb").resolve()),
        "blend": str((out / f"{name}.blend").resolve()),
    }
    with tempfile.TemporaryDirectory(prefix="ma_blender_") as td:
        sp = Path(td) / "build.py"
        ap = Path(td) / "args.json"
        sp.write_text(_BLENDER_SCRIPT, encoding="utf-8")
        ap.write_text(json.dumps(args), encoding="utf-8")
        try:
            r = subprocess.run(
                [str(exe), "--background", "--factory-startup", "--python", str(sp), "--", str(ap)],
                capture_output=True, text=True, timeout=300, cwd=td,
            )
        except subprocess.TimeoutExpired:
            return "TIMEOUT (5 min)"
        except Exception as e:
            return f"Erreur: {e}"
        log = (r.stdout or "") + (("\n[STDERR]\n" + r.stderr) if r.stderr else "")
        if r.returncode != 0 or "BLENDER_MODEL_OK" not in log:
            return log[-8000:] + f"\n[EXIT {r.returncode}]"
    made = [f"{p} ({p.stat().st_size} octets)" for p in (out / f"{name}.glb", out / f"{name}.blend") if p.exists()]
    return "Modèle créé :\n" + "\n".join(made) + "\nImport Godot : res://" + f"{name}.glb"


# --- Sculpt / photogrammétrie simplifiée / import de modèles libres -----------------

_SCULPT_EXTRA = r'''
for ob in [o for o in bpy.context.scene.objects if o.type == "MESH"]:
    bpy.ops.object.select_all(action="DESELECT")
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    if int(A.get("subdiv", 1)) > 0:
        mod = ob.modifiers.new("highdetail", "SUBSURF")
        mod.levels = int(A["subdiv"])
        mod.render_levels = int(A["subdiv"])
        try:
            bpy.ops.object.modifier_apply(modifier=mod.name)
        except Exception:
            pass
    tex = bpy.data.textures.new("sculpt_noise", type="CLOUDS")
    tex.noise_scale = float(A.get("noise_scale", 0.6))
    tex.noise_depth = int(A.get("noise_depth", 2))
    disp = ob.modifiers.new("sculpt_disp", "DISPLACE")
    disp.texture = tex
    disp.strength = float(A.get("strength", 0.3))
    try:
        bpy.ops.object.modifier_apply(modifier=disp.name)
    except Exception:
        pass
    for poly in ob.data.polygons:
        poly.use_smooth = True

'''

_SCULPT_SCRIPT = _BLENDER_SCRIPT.replace(
    "bpy.ops.wm.save_as_mainfile(filepath=out_blend)",
    _SCULPT_EXTRA + "\nbpy.ops.wm.save_as_mainfile(filepath=out_blend)",
)

_HEIGHTMAP_SCRIPT = r'''
import bpy, json, sys
from mathutils import Vector
with open(sys.argv[sys.argv.index("--") + 1], "r", encoding="utf-8") as f:
    A = json.load(f)
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)
img = bpy.data.images.load(A["image"], check_existing=False)
tex = bpy.data.textures.new("heightmap", type="IMAGE")
tex.image = img
tex.extension = "EXTEND"
n = max(8, min(160, int(A.get("subdiv", 48))))
bpy.ops.mesh.primitive_grid_add(x_subdivisions=n, y_subdivisions=n, size=float(A.get("size", 10)))
o = bpy.context.object
o.name = "heightmap_relief"
d = o.modifiers.new("displace", "DISPLACE")
d.texture = tex
d.texture_coords = "UV"
d.strength = float(A.get("height", 2.0))
d.mid_level = 0.5
bpy.context.view_layer.objects.active = o
bpy.ops.object.modifier_apply(modifier=d.name)
for p in o.data.polygons:
    p.use_smooth = True
m = bpy.data.materials.new("M_relief")
m.diffuse_color = (0.55, 0.58, 0.52, 1)
m.use_nodes = True
o.data.materials.append(m)
bpy.ops.wm.save_as_mainfile(filepath=A["blend"])
bpy.ops.export_scene.gltf(filepath=A["glb"], export_format="GLB", export_apply=True)
print("BLENDER_HEIGHTMAP_OK", A["glb"])
'''

_IMPORT_SCRIPT = r'''
import bpy, json, sys
from pathlib import Path
from mathutils import Vector
with open(sys.argv[sys.argv.index("--") + 1], "r", encoding="utf-8") as f:
    A = json.load(f)
src = A["model"]
ext = Path(src).suffix.lower()
if ext == ".obj":
    try:
        bpy.ops.wm.obj_import(filepath=src)
    except Exception:
        bpy.ops.import_scene.obj(filepath=src)
elif ext == ".fbx":
    bpy.ops.import_scene.fbx(filepath=src)
elif ext in (".glb", ".gltf"):
    bpy.ops.import_scene.gltf(filepath=src)
else:
    raise ValueError("Format non supporté: " + ext)
meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
if not meshes:
    raise RuntimeError("Aucun mesh importé")
corners = [o.matrix_world @ Vector(c) for o in meshes for c in o.bound_box]
lo = Vector(tuple(min(v[i] for v in corners) for i in range(3)))
hi = Vector(tuple(max(v[i] for v in corners) for i in range(3)))
center = (lo + hi) / 2
extent = max((hi - lo).x, (hi - lo).y, (hi - lo).z) or 1.0
scale = 4.0 / extent
for o in meshes:
    o.location = (o.location - center) * scale
    o.scale = o.scale * scale
bpy.ops.wm.save_as_mainfile(filepath=A["blend"])
bpy.ops.export_scene.gltf(filepath=A["glb"], export_format="GLB", export_apply=True)
print("BLENDER_IMPORT_OK", A["glb"])
'''


def _run_blender_script_with_args(script: str, args: dict, timeout: int = 300) -> str:
    exe = _find_blender()
    if not exe.exists():
        return f"Blender non trouvé ({exe}). Installez Blender ou définissez BLENDER_PATH."
    with tempfile.TemporaryDirectory(prefix="ma_blender_") as td:
        sp, ap = Path(td) / "build.py", Path(td) / "args.json"
        sp.write_text(script, encoding="utf-8")
        ap.write_text(json.dumps(args), encoding="utf-8")
        try:
            r = subprocess.run(
                [str(exe), "--background", "--factory-startup", "--python", str(sp), "--", str(ap)],
                capture_output=True, text=True, timeout=timeout, cwd=td,
            )
        except subprocess.TimeoutExpired:
            return f"TIMEOUT ({timeout}s)"
        except Exception as e:
            return f"Erreur: {e}"
        log = (r.stdout or "") + (("\n[STDERR]\n" + r.stderr) if r.stderr else "")
        if r.returncode != 0:
            return log[-8000:] + f"\n[EXIT {r.returncode}]"
        return log


def _result_files(out: Path, name: str) -> str:
    made = [f"{p} ({p.stat().st_size} octets)" for p in (out / f"{name}.glb", out / f"{name}.blend") if p.exists()]
    return "\n".join(made) + "\nImport Godot : res://" + f"{name}.glb"


@tool
def sculpt_model(
    kind: str,
    output_dir: str,
    name: str = "sculpt",
    subdiv: int = 1,
    strength: float = 0.3,
    noise_scale: float = 0.6,
) -> str:
    """Augmente le détail d'un modèle (subdivision + displacement procedurale) -> .glb haute densité.

    Args:
        kind: type de base (voir list_blender_kinds)
        subdiv: niveau de subdivision (1 ou 2 recommandé, 3 = très lourd)
        strength: amplitude du relief
        noise_scale: échelle du bruit de sculpture
    """
    if kind not in BLENDER_KINDS:
        return f"Type inconnu '{kind}'. Types: {', '.join(BLENDER_KINDS)}"
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    args = {
        "kind": kind, "color": [0.55, 0.6, 0.68], "seed": 0, "size": [4, 4, 6],
        "subdiv": max(0, min(3, int(subdiv))),
        "strength": max(0.0, min(2.0, float(strength))),
        "noise_scale": max(0.05, float(noise_scale)),
        "noise_depth": 2,
        "glb": str((out / f"{name}.glb").resolve()),
        "blend": str((out / f"{name}.blend").resolve()),
    }
    log = _run_blender_script_with_args(_SCULPT_SCRIPT, args)
    if "EXIT" in log or "Error" in log or "Traceback" in log:
        return log[-6000:]
    return "Sculpture haute densité créée :\n" + _result_files(out, name)


@tool
def heightmap_to_model(
    image_path: str,
    output_dir: str,
    name: str = "relief",
    subdiv: int = 48,
    height: float = 2.0,
    size: float = 10.0,
) -> str:
    """Convertit une image/heightmap/depth-map en mesh 3D (photogrammétrie simplifiée)."""
    src = Path(image_path)
    if not src.exists():
        return f"Image introuvable: {src}"
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    args = {
        "image": str(src.resolve()), "subdiv": subdiv, "height": height, "size": size,
        "glb": str((out / f"{name}.glb").resolve()),
        "blend": str((out / f"{name}.blend").resolve()),
    }
    log = _run_blender_script_with_args(_HEIGHTMAP_SCRIPT, args)
    if "EXIT" in log or "Traceback" in log:
        return log[-6000:]
    return "Relief 3D créé depuis l'image :\n" + _result_files(out, name)


@tool
def import_free_model(model_path: str, output_dir: str, name: str = "imported") -> str:
    """Importe un modèle libre (.obj/.fbx/.glb/.gltf), le centre/normalise et l'exporte en .glb Godot."""
    src = Path(model_path)
    if not src.exists():
        return f"Modèle introuvable: {src}"
    if src.suffix.lower() not in (".obj", ".fbx", ".glb", ".gltf"):
        return "Format non supporté (.obj, .fbx, .glb, .gltf attendus)."
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    args = {
        "model": str(src.resolve()),
        "glb": str((out / f"{name}.glb").resolve()),
        "blend": str((out / f"{name}.blend").resolve()),
    }
    log = _run_blender_script_with_args(_IMPORT_SCRIPT, args)
    if "EXIT" in log or "Traceback" in log:
        return log[-6000:]
    return "Modèle libre importé et normalisé :\n" + _result_files(out, name)

