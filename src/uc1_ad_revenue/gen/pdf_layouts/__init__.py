"""Layout registry: a new layout is a new module here plus its name in config/uc1/docs.yaml gen.layouts (no engine edit)."""
from uc1_ad_revenue.gen.pdf_layouts import layout_a, layout_b, layout_c

LAYOUTS = {"A": layout_a, "B": layout_b, "C": layout_c}


def render(doc: dict) -> bytes:
    mod = LAYOUTS[doc["layout"]]
    return mod.render(doc, mod.FORMATS["decoy" if doc.get("decoy") else "normal"])
