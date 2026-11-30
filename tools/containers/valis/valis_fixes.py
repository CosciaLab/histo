# Verbatim copy of Levente's valis_pipeline scripts/valis_fixes.py (commit 6df4c18); check_image.py uses it here.
# The pipeline's copy is bin/he_valis_fixes.py.
"""Everything this workflow changes inside VALIS 1.2.0 (the newest release, June 2025), in one place.

Source fixes rewrite one line of a VALIS function and stop if that line is not found exactly once, so another VALIS
version fails loudly instead of running with wrong code.

install()                  call once before registering
  1  prep_images_for_large_non_rigid_registration: the warp loop uses the field of the last slide for every slide
  2  NonRigidZImage.calc_deformation: one line indented too far; tiled micro fields only kept when a mask is given
  3  NonRigidTileRegistrar.reg_tile: RGB-only edge test also applied to an H&E / DAPI tile pair (crash)
  4  NonRigidTileRegistrar.calc: pqdm hides tile exceptions, which fail later as an empty tile
  5  Valis.measure_error: after tiled micro registration the reference keeps a zero field of the coarse grid (crash)
  6  valtils.get_ncpus_available: use the CPUs Slurm gave the job, not all CPUs of the node
given_rigid(...)           VALIS takes a given rigid transformation, but crashes on a missing attribute and then estimates
                           it again from its own (here wrong) feature matches; give it matches made from the transformation
bilinear_points()          during point-map export only: sample the displacement field bilinearly instead of fitting a
                           spline to billions of field pixels per call (hours per map)
"""
import contextlib
import inspect
import os
import re
import textwrap
from importlib.metadata import version

import numpy as np
from scipy.ndimage import map_coordinates
from valis import non_rigid_registrars, registration, serial_non_rigid, valtils, warp_tools

if version("valis-wsi") != "1.2.0":
    raise RuntimeError(f"valis_fixes.py is written for valis-wsi 1.2.0, found {version('valis-wsi')}")


def _rewrite(owner, name, old, new):
    """Replace `old` by new(indent) in the source of owner.name; `old` is a regex with one group: the indentation."""
    module = inspect.getmodule(owner)
    code = textwrap.dedent(inspect.getsource(getattr(owner, name)))
    found = re.findall(old, code)
    if len(found) != 1:
        raise RuntimeError(f"VALIS {name}: the place to fix was found {len(found)} times, not once")
    scope = {}
    exec(re.sub(old, lambda m: new(m.group(1)), code), vars(module), scope)
    setattr(owner, name, scope[name])


def install():
    _rewrite(registration.Valis, "prep_images_for_large_non_rigid_registration",
             r"\n( +)slide_obj = self.get_slide\(img_f_list\[i\]\)\n",
             lambda i: f"\n{i}slide_obj = self.get_slide(img_f_list[i])\n{i}dxdy = slide_obj.bk_dxdy if updating_non_rigid else None\n")
    _rewrite(serial_non_rigid.NonRigidZImage, "calc_deformation",
             r"\n( +)bk_dxdy_from_ref = bk_dxdy \+ moving_bk_dxdy\n",
             lambda i: f"\n{i[4:]}bk_dxdy_from_ref = bk_dxdy + moving_bk_dxdy\n")
    _rewrite(non_rigid_registrars.NonRigidTileRegistrar, "reg_tile",
             r'\n( +)if moving_tile.interpretation == "srgb":',
             lambda i: f'\n{i}if moving_tile.interpretation == "srgb" and fixed_tile.interpretation == "srgb":')
    _rewrite(non_rigid_registrars.NonRigidTileRegistrar, "calc",
             r"( )pqdm\(args, self.reg_tile, n_jobs=n_cpu, unit=\"image\", leave=None, argument_type='kwargs'\)",
             lambda i: f"{i}pqdm(args, self.reg_tile, n_jobs=n_cpu, unit=\"image\", leave=None, argument_type='kwargs', exception_behaviour='immediate')")
    measure_error = registration.Valis.measure_error

    def measure_error_without_stale_field(self, *args, **kwargs):
        _drop_stale_reference_field(self)
        return measure_error(self, *args, **kwargs)

    registration.Valis.measure_error = measure_error_without_stale_field
    cpus = int(os.environ.get("SLURM_CPUS_PER_TASK", os.cpu_count()))
    valtils.get_ncpus_available = lambda: max(2, cpus)  # VALIS subtracts one for its tile workers


def _drop_stale_reference_field(registrar):
    reference = registrar.get_ref_slide()
    if reference.stored_dxdy or registrar._full_displacement_shape_rc is None:
        return
    fields = [reference._fwd_dxdy_np, reference._bk_dxdy_np]  # raw arrays: the property would pad them to many GB
    shape = tuple(registrar._full_displacement_shape_rc)
    if not any(f is not None and tuple(f.shape[1:]) != shape for f in fields):
        return
    for f in fields:
        if f is not None and (f.ndim != 3 or f.shape[0] != 2 or np.any(f != 0)):
            raise RuntimeError("The reference has a nonzero displacement field; refusing to drop it")
    reference.stored_dxdy, reference.fwd_dxdy, reference.bk_dxdy = False, None, None


def given_rigid(px_to_um, width_px, fixed_um_to_other_um, fixed, other):
    """Patch Valis.rigid_register_partial so the rigid step reproduces a given transformation.

    px_to_um[name]: 3 x 3, full-resolution pixel of the file VALIS reads -> µm of that image (crop offset included).
    width_px[name]: full-resolution width of that file.
    VALIS image names are '<number>_<name>'. The feature matches are replaced by a 20 x 20 grid of points on the moving
    image and their positions under the given transformation, so VALIS' own fit returns that transformation."""
    original = registration.Valis.rigid_register_partial
    to_fixed_um = {fixed: np.eye(3), other: np.linalg.inv(fixed_um_to_other_um)}

    def rigid_register_partial(self, tform_dict=None):
        rigid = original(self, tform_dict)
        rigid.transformer = self.rigid_reg_kwargs["transformer"]

        def processed_to_um(image):  # pixel of the small image VALIS registers on -> µm
            name = image.name.split("_", 1)[1]
            full_per_processed = width_px[name] / image.image.shape[1]
            return px_to_um[name] @ np.diag([full_per_processed, full_per_processed, 1]), name

        for moving_index, fixed_index in rigid.iter_order:
            moving, target = rigid.img_obj_list[moving_index], rigid.img_obj_list[fixed_index]
            (m_to_um, m_name), (t_to_um, t_name) = processed_to_um(moving), processed_to_um(target)
            matrix = np.linalg.inv(t_to_um) @ np.linalg.inv(to_fixed_um[t_name]) @ to_fixed_um[m_name] @ m_to_um
            height, width = moving.image.shape[:2]
            xs, ys = np.meshgrid(np.linspace(0, width, 20), np.linspace(0, height, 20))
            on_moving = np.c_[xs.ravel(), ys.ravel()]
            on_target = on_moving @ matrix[:2, :2].T + matrix[:2, 2]
            moving.match_dict[target].matched_kp1_xy, moving.match_dict[target].matched_kp2_xy = on_moving, on_target
            target.match_dict[moving].matched_kp1_xy, target.match_dict[moving].matched_kp2_xy = on_target, on_moving
        return rigid

    registration.Valis.rigid_register_partial = rigid_register_partial


def _bilinear(xy, dxdy, displacement_shape_rc=None):
    points = np.atleast_2d(np.asarray(xy, float))
    if displacement_shape_rc is not None and tuple(displacement_shape_rc) != tuple(dxdy[0].shape):
        raise ValueError("Displacement grid dimensions do not match")
    moved = points.copy()
    for axis in range(2):
        moved[:, axis] += map_coordinates(dxdy[axis], [points[:, 1], points[:, 0]], order=1, mode="nearest", prefilter=False)
    return moved[0] if np.ndim(xy) == 1 else moved


@contextlib.contextmanager
def bilinear_points():
    spline = warp_tools.warp_xy_non_rigid
    warp_tools.warp_xy_non_rigid = _bilinear
    try:
        yield
    finally:
        warp_tools.warp_xy_non_rigid = spline
