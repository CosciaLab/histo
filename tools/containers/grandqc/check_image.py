# ruff: noqa: E402
"""Check the GrandQC image offline: load both models on CPU and run one 512 px patch through each."""

import os
import sys

import numpy as np
import segmentation_models_pytorch as smp
import timm
import torch

print(
    "python",
    sys.version.split()[0],
    "torch",
    torch.__version__,
    "smp",
    smp.__version__,
    "timm",
    timm.__version__,
)
print("grandqc commit", os.environ["GRANDQC_COMMIT"])

# As upstream's wsi_tis_detect.py, but encoder_weights=None: "imagenet" would download them.
tissue = smp.UnetPlusPlus(
    encoder_name="timm-efficientnet-b0", encoder_weights=None, classes=2, activation=None
)
print(
    "tissue load_state_dict:",
    tissue.load_state_dict(torch.load(os.environ["GRANDQC_TISSUE_MODEL"], map_location="cpu")),
)
artefact = torch.load(os.environ["GRANDQC_ARTEFACT_MODEL"], map_location="cpu", weights_only=False)
print("artefact model:", type(artefact).__name__, "out_channels", artefact.segmentation_head[0].out_channels)

prep = smp.encoders.get_preprocessing_fn("timm-efficientnet-b0", "imagenet")
patch = np.random.default_rng(0).integers(0, 255, (512, 512, 3), dtype=np.uint8)
x = torch.from_numpy(prep(patch).transpose(2, 0, 1).astype("float32")).unsqueeze(0)
for name, model in (("tissue", tissue), ("artefact", artefact)):
    model.eval()
    with torch.no_grad():
        y = model(x)
    print(name, "output", tuple(y.shape), "classes present", sorted(np.unique(y.argmax(1).numpy()).tolist()))
print("ok")
