"""Generic reviewer labels (shared by both apps): no email or user name is ever shown on screen. The real identity is still what gets stored (audit); only the display is masked. No Streamlit."""
import re

EMAIL = re.compile(r"[\w.+'-]+\x40[\w-]+(?:\.[\w-]+)+")


class Reviewers:
    """Maps each distinct identity seen in a session to 'Reviewer 1', 'Reviewer 2', ... in the order first seen."""

    def __init__(self, known: str | None = None):
        self.names: dict[str, str] = {}
        if known:
            self.label(known)

    def label(self, who: str) -> str:
        return self.names.setdefault(who, f"Reviewer {len(self.names) + 1}")

    def mask(self, text):
        """Text with every email address and the signed-in identity replaced by its label. Non-strings pass through."""
        if not isinstance(text, str):
            return text
        for who in list(self.names):
            if who and who in text:
                text = text.replace(who, self.names[who])
        return EMAIL.sub(lambda m: self.label(m.group(0)), text)

    def mask_frame(self, df):
        return df.map(self.mask) if hasattr(df, "map") else df.applymap(self.mask)


def dollars(text: str) -> str:
    """Markdown reads a pair of dollar signs as a formula: escape them so prices print as prices."""
    return text.replace("$", "\\$")
