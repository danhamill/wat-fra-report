"""Shared presentation for standalone and archived report headers."""

from collections.abc import Mapping, Sequence
from html import escape


REPORT_HEADER_STYLE = """
.hero{background:linear-gradient(120deg,#123b5d,#146c94);color:#fff;padding:28px;border-radius:12px}
.hero h1{margin:0 0 8px}.hero-subtitle{margin:0;color:#e4f1f7}
.hero-meta{display:grid;grid-template-columns:max-content minmax(0,1fr);align-items:center;gap:10px;margin-top:18px;padding:12px 14px;background:#ffffff14;border:1px solid #ffffff38;border-radius:8px}
.hero-meta-label{font-weight:700;color:#d9edf7}
.hero-meta code{display:block;min-width:0;padding:7px 10px;color:#fff;background:#092f4dbf;border:1px solid #ffffff2e;border-radius:5px;overflow-wrap:anywhere;white-space:normal}
.hero a{color:#fff;font-weight:700;text-underline-offset:3px}.hero-nav{margin-top:14px}
@media(max-width:700px){.hero{padding:20px}.hero-meta{grid-template-columns:1fr}}
"""


def render_report_header(
    title: str,
    subtitle: str,
    fields: Sequence[tuple[str, str]],
    archive_metadata: Mapping[str, str] | None,
) -> str:
    metadata = "".join(
        f'<span class="hero-meta-label">{escape(label)}</span><code>{escape(value)}</code>'
        for label, value in fields
    )
    navigation = ""
    if archive_metadata:
        model_state = archive_metadata.get("model_state_fingerprint")
        if model_state:
            metadata += f'<span class="hero-meta-label">Model state</span><code>{escape(model_state)}</code>'
        if (fingerprint := archive_metadata.get("fingerprint")) and fingerprint != model_state:
            metadata += f'<span class="hero-meta-label">Report input state</span><code>{escape(fingerprint)}</code>'
        if manifest := archive_metadata.get("manifest"):
            metadata += (
                '<span class="hero-meta-label">Evidence</span>'
                f'<a href="{escape(manifest, quote=True)}">manifest.json</a>'
            )
        if catalog := archive_metadata.get("model_state_catalog"):
            navigation = (
                '<nav class="hero-nav" aria-label="Related reports">'
                f'<a href="{escape(catalog, quote=True)}">Reports for this model state</a></nav>'
            )
    return (
        f'<section class="hero"><h1>{escape(title)}</h1><p class="hero-subtitle">{escape(subtitle)}</p>'
        f'<div class="hero-meta">{metadata}</div>{navigation}</section>'
    )
