"""Check the VALIS image offline: imports, Levente's fixes, the bundled Bio-Formats JVM, a rigid registration."""

import sys
import tempfile
from importlib.metadata import version
from pathlib import Path

import jpype
import numpy as np
import tifffile
from scipy.ndimage import gaussian_filter
from valis import registration, slide_io

sys.path.insert(0, "/opt")
import valis_fixes  # noqa: E402

for pkg in ("valis-wsi", "torch", "kornia", "numpy", "pyvips", "scyjava", "jpype1", "zarr", "pytest"):
    print(pkg, version(pkg))
jar = Path(slide_io.__file__).parent / "bioformats_package.jar"
assert jar.is_file(), f"missing {jar}"

valis_fixes.install()

tmp = Path(tempfile.mkdtemp())
# init_jvm rewrites a list inside the package, which is read-only in a .sif.
slide_io.BF_FORMAT_F = str(tmp / "bf_formats.txt")
slide_io.init_jvm()
print("jvm classpath", jpype.getClassPath())
assert str(jar) in jpype.getClassPath(), "JVM did not start from the bundled jar"
print("bio-formats", slide_io.loci.formats.FormatTools.VERSION)
for cache in (".m2", ".jgo"):
    assert not (Path.home() / cache).exists(), f"~/{cache} exists: something used Maven"

# One textured field; the grey (IF-like) and RGB (H&E-like) views are 512 px crops offset by SHIFT.
SHIFT = np.array([23, 17])  # x, y of the H&E crop in the grey crop's frame
rng = np.random.default_rng(0)
field = gaussian_filter(rng.random((600, 600)), 3) + gaussian_filter(rng.random((600, 600)), 10)
field = (field - field.min()) / np.ptp(field)
# VALIS masks out background, so the texture sits in a lobed (non-convex) tissue blob.
yy, xx = np.mgrid[:600, :600] - 290.0
theta = np.arctan2(yy, xx)
field *= np.hypot(yy, xx) < 160 + 40 * np.sin(3 * theta) + 25 * np.cos(5 * theta)
grey = (field[:512, :512] * 255).astype(np.uint8)
crop = field[SHIFT[1] : SHIFT[1] + 512, SHIFT[0] : SHIFT[0] + 512]
rgb = (255 - crop[..., None] * np.array([60, 140, 90])).astype(np.uint8)
src = tmp / "src"
src.mkdir()
tifffile.imwrite(src / "if.tif", grey)
tifffile.imwrite(src / "he.tif", rgb, photometric="rgb")

registrar = registration.Valis(
    str(src),
    str(tmp / "out"),
    reference_img_f=str(src / "if.tif"),
    align_to_reference=True,
    non_rigid_registrar_cls=None,
)
registrar.non_rigid_reg_kwargs = {}  # VALIS 1.2.0 cleanup() expects it, but only non-rigid sets it
rigid, _, _ = registrar.register()
assert rigid is not None, "register() failed; see the traceback above"
he, ref = registrar.get_slide("he"), registrar.get_slide("if")
xy = np.array([[100.0, 100.0], [400.0, 300.0]])
moved = he.warp_xy_from_to(xy, ref, non_rigid=False)
err = np.abs(moved - (xy + SHIFT)).max()
print("rigid max error (px)", round(float(err), 2))
assert err < 3, moved
registration.kill_jvm()
print("ok")
