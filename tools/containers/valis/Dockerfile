# VALIS 1.2.0 with the pins of Levente's valis_pipeline envs/valis.yml (commit 6df4c18); no network at run time.
FROM mambaorg/micromamba:2.10.0

USER root

# Conda part of envs/valis.yml.
RUN micromamba install -y -n base -c conda-forge --override-channels \
        python=3.11 libvips=8.18.7 pyvips=3.2.0 openslide=4.0.1 openjdk=17 maven=3.10.0 pip \
    && micromamba clean -a -y

# Apptainer and Nextflow skip the micromamba entrypoint, so nothing activates the env.
ENV PATH=/opt/conda/bin:$PATH \
    JAVA_HOME=/opt/conda/lib/jvm \
    TORCH_HOME=/opt/torch \
    VALIS_VERSION=1.2.0

# Pip part of envs/valis.yml, plus pytest for the unit tests run in this image.
RUN pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu \
        torch==2.14.1+cpu torchvision==0.29.1+cpu valis-wsi==1.2.0 kornia==0.8.3 numpy==1.26.4 scipy==1.17.1 \
        scikit-image==0.26.0 opencv-contrib-python-headless==4.9.0.80 tifffile==2026.3.3 imagecodecs==2026.1.14 \
        aicspylibczi==3.3.1 pandas==3.0.6 pyyaml==6.0.3 zarr==3.0.10 pytest==9.2.0

# init_jvm uses a jar next to slide_io.py if present; otherwise scyjava fetches Bio-Formats from Maven.
ADD --checksum=sha256:c6e60665d53a334b66e4d635340151f403dfe57a64704c573dd4c03b873befb9 --chmod=644 \
    https://downloads.openmicroscopy.org/bio-formats/8.5.0/artifacts/bioformats_package.jar \
    /opt/conda/lib/python3.11/site-packages/valis/bioformats_package.jar

# Importing valis.registration builds DISK + LightGlue, which download weights; bake those VALIS offers.
RUN python -c "from valis import feature_detectors as fd, feature_matcher as fm; \
[fm.LightGlueMatcher(d) for d in (fd.DiskFD(), fd.DeDoDeFD())]" \
    && test -x "$JAVA_HOME/bin/java"

COPY check_image.py valis_fixes.py /opt/
