# GrandQC (cpath-ukk/grandqc) with its tissue and MPP 1.5 artefact weights baked in; CPU only, no network at run time.
# GrandQC is CC BY-NC-SA 4.0 (tissue weights CC BY-NC 4.0): non-commercial use only; see README.md.
FROM python:3.11.18-slim-bookworm

ARG GRANDQC_COMMIT=002688d74a4ac86dfbb816a96df8461d6080f88a

# procps: Nextflow reads task metrics with ps.
RUN apt-get update && apt-get install -y --no-install-recommends git procps \
    && rm -rf /var/lib/apt/lists/*

# The artefact checkpoint is a pickled smp 0.3.1 Unet (timm 0.4.12 modules), so these pins are what loads it;
# torch 2.0.1 and six (pretrainedmodels imports it) are upstream's requirements.txt pins. tifffile, imagecodecs and numpy as in the valis image.
RUN pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu \
        torch==2.0.1+cpu torchvision==0.15.2+cpu segmentation-models-pytorch==0.3.1 timm==0.4.12 \
        pretrainedmodels==0.7.4 efficientnet-pytorch==0.7.1 numpy==1.26.4 opencv-python-headless==4.7.0.72 \
        pillow==10.4.0 six==1.16.0 tifffile==2026.3.3 imagecodecs==2026.1.14

# Source for the licence and for reference; he_qc.py reimplements its inference and imports none of it.
RUN git clone https://github.com/cpath-ukk/grandqc /opt/grandqc-src \
    && git -C /opt/grandqc-src checkout "${GRANDQC_COMMIT}" && rm -rf /opt/grandqc-src/.git /opt/grandqc-src/Figures

# Zenodo 14507273 (tissue) and 14041538 (artefacts); sha256 of the files whose Zenodo md5 matched.
ADD --checksum=sha256:0e3577628a553774419a5b87a2947531988e07175b9e1a8048f53b6188f4d76e --chmod=644 \
    https://zenodo.org/api/records/14507273/files/Tissue_Detection_MPP10.pth/content \
    /opt/grandqc/models/td/Tissue_Detection_MPP10.pth
ADD --checksum=sha256:6e90ec8548d4050734c30e30d5ca7fe67e84b59b1dd8ae338447dad90bae4ff1 --chmod=644 \
    https://zenodo.org/api/records/14041538/files/GrandQC_MPP15.pth/content \
    /opt/grandqc/models/qc/GrandQC_MPP15.pth
# ADD --chmod=644 also gives the parent dirs it creates 644; Apptainer runs as the user, who then cannot enter them.
RUN chmod -R a+rX /opt/grandqc

ENV GRANDQC_COMMIT=${GRANDQC_COMMIT} \
    GRANDQC_TISSUE_MODEL=/opt/grandqc/models/td/Tissue_Detection_MPP10.pth \
    GRANDQC_ARTEFACT_MODEL=/opt/grandqc/models/qc/GrandQC_MPP15.pth

COPY check_image.py /opt/check_image.py
