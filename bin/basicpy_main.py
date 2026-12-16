#!/usr/bin/env python3
import argparse
import logging
from argparse import ArgumentParser as AP
import os
from os.path import splitext
from pathlib import Path

import dask
import jax
import numpy as np
import bioio_bioformats
from basicpy import BaSiC
import scyjava
import tifffile

# Patched from labsyspharm/basicpy-docker-mcmicro 1.2.0 (patch5 image):
# Bio-Formats reads .czi without stitching; `--autotune` replaces the inverted
# `--no_autotune`; folder input removed (`aicsimageio` was never imported).


logging.basicConfig(
    format="%(asctime)s.%(msecs)03d %(name)-20s %(levelname)-8s : %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    level=logging.WARNING,
    force=True,
)
logger = logging.getLogger("basicpy-docker-mcmicro")
logger.setLevel(logging.INFO)


def get_args():
    description = """Calculate the flatfield and darkfield of a RAW image using the BaSiC algorithm."""

    parser = AP(
        description=description, formatter_class=argparse.RawDescriptionHelpFormatter
    )

    inputs = parser.add_argument_group(
        title="Required Input", description="Paths to required inputs"
    )

    inputs.add_argument(
        "-i",
        "--input",
        dest="input",
        action="store",
        required=True,
        help="Path to input file",
    )

    output = parser.add_argument_group(
        title="Output", description="Paths to output file"
    )
    output.add_argument(
        "-o",
        "--output_folder",
        dest="output_folder",
        action="store",
        required=True,
        help="Path to output folder",
    )

    optional = parser.add_argument_group(
        title="Optional Input for the tool",
        description="Optional arguments for the tool",
    )
    optional.add_argument(
        "-sf",
        "--smoothness_flatfield",
        dest="smoothness_flatfield",
        action="store",
        required=False,
        type=float,
        default=2.5,
        help="Larger value makes the flatfield smoother.",
    )
    optional.add_argument(
        "-sd",
        "--smoothness_darkfield",
        dest="smoothness_darkfield",
        action="store",
        required=False,
        type=float,
        default=5.0,
        help="Larger value makes the darkfield smoother.",
    )
    optional.add_argument(
        "-sc",
        "--sparse_cost_darkfield",
        dest="sparse_cost_darkfield",
        action="store",
        required=False,
        type=float,
        default=0.01,
        help="Larger value encorages the darkfield sparseness.",
    )
    optional.add_argument(
        "-mi",
        "--max_reweight_iterations",
        dest="max_reweight_iterations",
        action="store",
        required=False,
        type=int,
        default=20,
        help="Maximum number of reweighting iterations.",
    )
    optional.add_argument(
        "-df",
        "--darkfield",
        dest="darkfield",
        action="store_true",
        required=False,
        default=False,
        help="Flag to calculate the darkfield [default=False].",
    )
    optional.add_argument(
        "-at",
        "--autotune",
        dest="autotune",
        action="store_true",
        required=False,
        default=False,
        help="Flag to autotune the parameters [default=False].",
    )
    optional.add_argument(
        "-ie",
        "--ignore_single_image_error",
        dest="ignore_single_image_error",
        action="store_true",
        required=False,
        default=False,
        help="Ignore error for single-sited image [default=False].",
    )
    optional.add_argument(
        "-f",
        "--fitting_mode",
        dest="fitting_mode",
        choices=["ladmap", "approximate"],
        action="store",
        required=False,
        default="ladmap",
        help="Fitting mode to use, ladmap or approximate [default = 'ladmap'].",
    )
    optional.add_argument(
        "-d",
        "--device",
        dest="device",
        choices=["cpu", "gpu"],
        action="store",
        required=False,
        default="cpu",
        help="Device to use, cpu or gpu [default = 'cpu'].",
    )
    optional.add_argument(
        "-s",
        "--sort_intensity",
        action="store_true",
        dest="sort_intensity",
        required=False,
        default=False,
        help="If True, sort the intensity pixelwise (suitable for non-timelapse images).",
    )
    optional.add_argument(
        "--fourier_l0_norm_cost_coef",
        dest="autotune_fourier_l0_norm_cost_coef",
        action="store",
        required=False,
        type=float,
        default=1e4,
        help="Relative weight of the l0 norm cost in the Fourier domain for autotuning.",
    )
    optional.add_argument(
        "--output-flatfield",
        dest="output_flatfield",
        required=False,
        default=None,
        help="Filename for flatfield output. If empty will default to {input filename}. A sufix will be added to differenciate between flatfield and darkfield.",
    )
    optional.add_argument(
        "--output-darkfield",
        dest="output_darkfield",
        required=False,
        default=None,
        help="Filename for darkfield output. If empty will default to {input filename}. A sufix will be added to differenciate between flatfield and darkfield.",
    )

    arg = parser.parse_args()

    arg.input = Path(arg.input)
    arg.output_folder = Path(arg.output_folder)

    if arg.output_flatfield is None:
        arg.output_flatfield = splitext(arg.input.name)[0]

    if arg.output_darkfield is None:
        arg.output_darkfield = splitext(arg.input.name)[0]

    return arg


def main(args):
    if args.device == "cpu":
        jax.config.update("jax_platforms", "cpu")

    basic = BaSiC(
        smoothness_flatfield=args.smoothness_flatfield,
        smoothness_darkfield=args.smoothness_darkfield,
        sparse_cost_darkfield=args.sparse_cost_darkfield,
        max_reweight_iterations=args.max_reweight_iterations,
        fitting_mode=args.fitting_mode,
        get_darkfield=args.darkfield,
        sort_intensity=args.sort_intensity,
        resize_mode='skimage_dask',
    )

    flatfields = []
    darkfields = []

    if 'BASICPY_DOCKER_MCMICRO' in os.environ:
        # Container-only cache paths; outside the container keep scyjava defaults.
        container_scyjava_base = Path('/opt/scyjava')
        scyjava.config.set_cache_dir(container_scyjava_base / '.jgo')
        scyjava.config.set_m2_repo(container_scyjava_base / '.m2' / 'repository')

    dask.config.set(scheduler='synchronous')

    if args.input.is_file():
        logger.info(f"opening image at {args.input}")
        # PATCH: Bio-Formats autostitches CZI tiles into one field by default,
        # leaving BaSiC nothing to fit.
        reader_kwargs = {}
        if args.input.suffix.lower() == ".czi":
            reader_kwargs["options"] = {
                "zeissczi.autostitch": False,
                "zeissczi.attachments": False,
            }
        image = bioio_bioformats.Reader(args.input, **reader_kwargs)
        if image.dims.order not in ('TCZYX', 'MTCZYX'):
            raise RuntimeError(
                f"Unexpected image dimension order: {image.dims.order}"
            )
        istack = image.get_xarray_dask_stack(
            drop_non_matching_scenes=True,
            scene_character='M',
        )
        if istack.dims != ('M', 'T', 'C', 'Z', 'Y', 'X'):
            raise RuntimeError(
                f"Unexpected stack dimension order: {istack.dims}"
            )
        istack = istack.stack(I=('M', 'T', 'Z')).transpose('C', 'I', 'Y', 'X')
        n_fields = len(istack.coords['I'])
        logger.info(
            f"scenes: {len(image.scenes)}, fields for fitting: {n_fields}"
        )
        if n_fields < 2 and not args.ignore_single_image_error:
            raise RuntimeError(
                "The image is single sited. Was it saved in the correct way?"
            )

        ### PATCH OVER

        for c, channel_stack in enumerate(istack, 1):
            logger.info(f'Begin processing channel {c}')
            channel_data = channel_stack.data
            if args.autotune:
                logger.info('Autotuning parameters')
                channel_data = channel_data.compute()
                basic.autotune(
                    channel_data,
                    fourier_l0_norm_cost_coef=args.autotune_fourier_l0_norm_cost_coef,
                )
            logger.info('Generating illumination correction profiles')
            basic.fit(channel_data)
            flatfields.append(basic.flatfield)
            darkfields.append(basic.darkfield)
            logger.info(f'End processing channel {c}')

    else:
        raise RuntimeError(f"Folders of tiles are not supported (see #171); give one file: {args.input}")

    flatfields = np.array(flatfields)
    darkfields = np.array(darkfields)

    flatfield_path = args.output_folder / f'{args.output_flatfield}-ffp.ome.tif'
    darkfield_path = args.output_folder / f'{args.output_darkfield}-dfp.ome.tif'

    tf_kwargs = dict(
        photometric='minisblack',
        compression='adobe_deflate',
        predictor=True,
        ome=True,
    )
    tifffile.imwrite(flatfield_path, flatfields, **tf_kwargs)
    tifffile.imwrite(darkfield_path, darkfields, **tf_kwargs)


if __name__ == "__main__":
    args = get_args()
    main(args)
