"""Every DOI the site links has a local BibTeX entry, so the build never fetches from doi.org."""

import re

from site_reference import PAGES, REPO, TOOL_OVERRIDES, render_module_facts

# What MyST resolves: doi.org URLs and doi: links. Plain-text "doi: 10..." is not a link.
LINKED_DOI = re.compile(r"(?:doi\.org/|doi:)(10\.\d{4,9}/[^\s\"'`<>()\[\],;]+)", re.IGNORECASE)


def linked_dois(text: str) -> set[str]:
    return {m.rstrip(".").lower() for m in LINKED_DOI.findall(text)}


def site_text() -> str:
    pages = [REPO / "CITATIONS.md"] + [
        p
        for p in (REPO / "site").rglob("*.md")
        if not {"_build", "_generated", "node_modules"} & set(p.parts)
    ]
    # Module pages are generated at build time from meta.yml, so render them here.
    generated = [
        render_module_facts([REPO / d for d in dirs], REPO / "containers.tsv", TOOL_OVERRIDES.get(slug))
        for slug, dirs in PAGES.items()
    ]
    return "\n".join([p.read_text() for p in pages] + generated)


def test_linked_dois_parse():
    text = "[x](https://doi.org/10.1093/nar/gkae1010) doi:10.7717/peerj.453. doi: 10.1038/nbt.3820"
    assert linked_dois(text) == {"10.1093/nar/gkae1010", "10.7717/peerj.453"}


def test_every_linked_doi_has_a_bib_entry():
    bib = (REPO / "site" / "references.bib").read_text()
    listed = {d.lower() for d in re.findall(r"doi\s*=\s*\{([^}]+)\}", bib, re.IGNORECASE)}
    missing = sorted(linked_dois(site_text()) - listed)
    assert not missing, f"add to site/references.bib (doi.org, Accept: application/x-bibtex): {missing}"
