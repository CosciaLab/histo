// Function library vendored from nf-core/sopa at c2b4e5f. New sopa params go in extractSubArgs() or segmentationSpecs().
// Kept flat despite lint (local_component_structure): as utils/main.nf it fails the stub/versions hooks.

def stringifyItem(String key, value) {
    key = key.replace('_', '-')

    def option = "--${key}"

    if (value instanceof Boolean) {
        return value ? option : "--no-${key}"
    }
    if (value instanceof List) {
        return value.collect { v -> "${option} ${stringifyValueForCli(v)}" }.join(" ")
    }
    if (value instanceof Map) {
        return "${option} \"" + stringifyValueForCli(value) + "\""
    }
    return "${option} ${stringifyValueForCli(value)}"
}

def stringifyValueForCli(value) {
    if (value instanceof Map) {
        return "{" + value.collect { k, v -> "'${k}': ${stringifyValueForCli(v)}" }.join(", ") + "}"
    }
    if (value instanceof List) {
        return "[" + value.collect { item -> stringifyValueForCli(item) }.join(", ") + "]"
    }
    if (value instanceof String) {
        return "'${value}'"
    }
    if (value instanceof Boolean) {
        return value ? "True" : "False"
    }
    if (value instanceof Number) {
        return value.toString()
    }
    return "'${value.toString()}'"
}

def extractSubArgs(Map args, String group) {
    if (group == "tissue_segmentation") {
        return [
            level: args.level,
            mode: args.mode,
            kwargs: args.tissue_segmentation_kwargs,
        ]
    } else if (group == "image_patches") {
        return [
            patch_width_pixel: args.patch_width_pixel,
            patch_overlap_pixel: args.patch_overlap_pixel,
        ]
    } else {
        error("Unknown argument group: ${group}")
    }
}

// Targets to segment; cells unless segment_cells is false (null counts as on, as for a partial map), nuclei opt-in.
// Truthiness, not == true: a bare flag arrives as the String "true" (rejectStringBooleans refuses any other text).
def segmentationTargets(Map args) {
    def targets = []
    if (args.segment_cells == null || args.segment_cells) {
        targets << 'cells'
    }
    if (args.segment_nuclei) {
        targets << 'nuclei'
    }
    return targets
}

// One spec per enabled method x target. Unset values are dropped, not defaulted: sopa's
// defaults are applied per method downstream.
def segmentationSpecs(Map args) {
    def specs = []
    def targets = segmentationTargets(args)
    def image = args.use_projection ? 'projected' : 'full'
    def segmentation_kwargs = [
        min_area: toNumber('min_area_pixels2', args.min_area_pixels2),
        clip_limit: toNumber('clip_limit', args.clip_limit),
        clahe_kernel_size: toNumber('clahe_kernel_size', args.clahe_kernel_size),
        gaussian_sigma: toNumber('gaussian_sigma', args.gaussian_sigma),
        // sopa skips patches narrower than this; a sliver within the overlap is segmented by its neighbours.
        min_patch_size: toNumber('patch_overlap_pixel', args.patch_overlap_pixel),
    ].findAll { _k, v -> v != null }

    if (args.use_cellpose) {
        targets.each { target ->
            def channels
            if (args.use_projection) {
                channels = target == 'cells' ? ['cell', 'nuclear'] : ['nuclear']
            } else {
                def names = getChannels(args.cellpose_channels, false)
                channels = target == 'cells' ? names : [names.last()]
            }
            specs << [
                name: "cellpose_${target}".toString(),
                method: 'cellpose',
                target: target,
                image: image,
                channels: channels,
                // diameter: sopa requires it; cellpose 4 rescales by 30 / diameter, so 30 means no rescaling.
                method_kwargs: [
                    diameter: 30,
                    flow_threshold: toNumber('flow_threshold', args.flow_threshold),
                    cellprob_threshold: toNumber('cellprob_threshold', args.cellprob_threshold),
                    pretrained_model: args.pretrained_model,
                ].findAll { _k, v -> v != null },
                // Python dict text as given; segment_patches.py parses it and merges it into method_kwargs.
                method_kwargs_extra: args.cellpose_kwargs,
                segmentation_kwargs: segmentation_kwargs,
                gpu: args.use_gpu ? true : false,
            ]
        }
    }
    if (args.use_instanseg) {
        targets.each { target ->
            specs << [
                name: "instanseg_${target}".toString(),
                method: 'instanseg',
                target: target,
                // The projection is Cellpose's input only; its channels do not exist for InstanSeg.
                image: 'full',
                channels: getChannels(args.instanseg_channels, true),
                method_kwargs: [
                    model_type: args.instanseg_model_type,
                    pixel_size: pixelSize(args),
                    target: target,
                ].findAll { _k, v -> v != null },
                method_kwargs_extra: args.instanseg_kwargs,
                segmentation_kwargs: segmentation_kwargs,
                gpu: args.use_gpu ? true : false,
            ]
        }
    }
    return specs
}

// Channels may be a string or a number (schema type ["string", "integer"]); left untyped so
// Groovy does not coerce silently.
def getChannels(channels, Boolean allow_null = false) {
    if (channels == null) {
        if (allow_null) {
            return null
        }
        error("cellpose_channels is required but was not set.")
    }

    if (!(channels instanceof CharSequence) && !(channels instanceof Number)) {
        error("The channels parameter must be channel names separated by space, comma or " +
            "pipe characters, or a single channel number. Got a ${channels.getClass().simpleName}: ${channels}")
    }

    return channels.toString().split(/[ ,|]+/).findAll { name -> name }
}

// µm per pixel from pixel_size, or its deprecated alias instanseg_pixel_size; params cannot be
// reassigned, so every read goes through here.
def pixelSize(Map args) {
    def a = toNumber('pixel_size', args.pixel_size)
    def b = toNumber('instanseg_pixel_size', args.instanseg_pixel_size)
    if (a != null && b != null && a != b) {
        error("pixel_size (${a}) and the deprecated instanseg_pixel_size (${b}) differ; set only pixel_size.")
    }
    return a != null ? a : b
}

// Command-line values arrive as Strings and params cannot be reassigned, so numbers are parsed
// where used: in arithmetic "3000" * 0.65 is string repetition, and in kwargs JSON a str for sopa.
def toNumber(String name, value) {
    if (value == null || value instanceof Number) {
        return value
    }
    if (value instanceof CharSequence) {
        def text = value.toString().trim()
        if (text.isInteger()) {
            return text.toInteger()
        }
        if (text.isBigDecimal()) {
            return text.toBigDecimal()
        }
    }
    error("${name} must be a number, got '${value}'")
}

// Patch indices 0..n_patches-1 in consecutive batches of at most per_task, one task each.
def patchBatches(int n_patches, int per_task) {
    if (n_patches < 1) {
        error("n_patches must be at least 1, got ${n_patches}")
    }
    if (per_task < 1) {
        error("patches_per_task must be at least 1, got ${per_task}")
    }
    // collate(3) turns [0, 1, 2, 3] into [[0, 1, 2], [3]]: the last batch keeps the remainder.
    return (0..<n_patches).collate(per_task)
}

// GB one InstanSeg patch task asks for. Per megapixel at the model's 0.5 µm/px, peak_rss is flat
// to ~4 channels, then ~0.25 GB per channel (test7, dropbox run 00009); ~1.2x headroom.
def instansegMemoryGB(int n_channels, patch_width, pixel_size) {
    patch_width = toNumber('patch_width_pixel', patch_width)
    pixel_size = toNumber('pixel_size', pixel_size)
    def megapixels = Math.pow(patch_width * pixel_size / 0.5, 2) / 1e6
    return Math.ceil(2 + megapixels * instansegGBPerMegapixel(n_channels)) as int
}

def instansegGBPerMegapixel(int n_channels) {
    return Math.max(1.3, 0.3 * n_channels)
}

// Largest patch_width_pixel, in steps of 100, whose request stays within gigabytes.
def instansegMaxPatchWidth(int n_channels, gigabytes, pixel_size) {
    pixel_size = toNumber('pixel_size', pixel_size)
    def megapixels = (gigabytes - 2) / instansegGBPerMegapixel(n_channels)
    return ((Math.sqrt(megapixels * 1e6) * 0.5 / pixel_size / 100) as int) * 100
}

// Stopgap until InstanSeg's GPU memory is measured (ROADMAP): with use_gpu, at most this many channels.
def instansegGpuMaxChannels() {
    return 10
}

// Upper bounds of the slide tiers in bytes, decimal GB; at or above the last is huge. Documented in docs/usage.md.
def sizeTierBounds() {
    return [tiny: 1e9, small: 50e9, medium: 200e9]
}

// Resource tier of a sample from its input bytes; conf/sizes.config keys every request on it.
def sizeTier(Long bytes) {
    def bounds = sizeTierBounds()
    return bounds.find { _tier, bound -> bytes < bound }?.key ?: 'huge'
}

// Bytes of the given files, directories summed recursively; null when a size cannot be read (e.g. remote).
def inputBytes(List paths) {
    def sizes = paths.collect { path -> pathBytes(path instanceof java.nio.file.Path ? path : file(path.toString())) }
    return sizes.contains(null) ? null : sizes.sum(0L)
}

// One path's bytes for inputBytes. Existence is checked first, so only an unreadable size gives null.
def pathBytes(java.nio.file.Path path) {
    if (!path.exists()) {
        error("Input not found: ${path}")
    }
    try {
        // The input itself is resolved, so a linked directory is walked; links inside are not
        // followed (a launch dir's work/ links back to it), but a linked file still counts its target.
        def real = path.toRealPath()
        if (!java.nio.file.Files.isDirectory(real)) {
            return java.nio.file.Files.size(real)
        }
        // withCloseable: Files.walk holds directory handles until closed.
        return java.nio.file.Files.walk(real).withCloseable { walk ->
            walk.filter { f -> java.nio.file.Files.isRegularFile(f) }.mapToLong { f -> java.nio.file.Files.size(f) }.sum()
        }
    }
    catch (java.io.IOException _e) {
        return null
    }
    catch (java.io.UncheckedIOException _e) {
        return null
    }
    catch (UnsupportedOperationException _e) {
        return null
    }
}

// Marker names InstanSeg reads when instanseg_channels is unset: nuclear stains, plus markers
// when segmenting cells. Autofluorescence and blank channels are left out.
def defaultInstansegChannels(List rows, String target) {
    def roles = target == 'nuclei' ? ['dna'] : ['dna', 'marker']
    return rows.findAll { row -> row.channel_role in roles }.collect { row -> row.marker_name }
}

// Marker names Nimbus scores when nimbus_channels is unset: the marker channels only.
def defaultNimbusChannels(List rows) {
    return rows.findAll { row -> row.channel_role == 'marker' }.collect { row -> row.marker_name }
}

// [marker_name, uniprot_id] of each row VirTues embeds, in sheet order.
def virtuesChannels(List rows) {
    return rows.findAll { row -> row.uniprot_id }.collect { row -> [row.marker_name, row.uniprot_id] }
}

// Marker names VirTues leaves out: the rows without a uniprot_id.
def virtuesUnembedded(List rows) {
    return rows.findAll { row -> !row.uniprot_id }.collect { row -> row.marker_name }
}

// One spec per learned-features model.
def featureSpecs(Map args) {
    def specs = []
    if (args.use_nimbus) {
        specs << [
            name: 'nimbus',
            model: 'nimbus',
            channels: getChannels(args.nimbus_channels, true),
            pixel_size: pixelSize(args),
            gpu: args.use_gpu ? true : false,
        ]
    }
    if (args.use_virtues) {
        specs << [
            name: 'virtues',
            model: 'virtues',
            channels: null,
            pixel_size: pixelSize(args),
            stats: args.virtues_stats ?: null,
            gpu: args.use_gpu ? true : false,
        ]
    }
    return specs
}

def argsCLI(String group = null, Map args = null) {
    args = args ?: params

    if (group != null) {
        args = extractSubArgs(args, group)
    }

    return args
        .findAll { _key, _value -> _value != null }
        .collect { key, value -> stringifyItem(key, value) }
        .join(" ")
}


def argsToSpatialData(Map meta, String fullres_image_file) {
    // Bio-Formats-readable OME-TIFF is the only input; sopa's other readers are out of scope.
    def args = [
        technology: "ome_tif",
        kwargs: [:],
    ]

    return argsCLI(null, args)
}
