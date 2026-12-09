"""Post-processing for report text before it reaches the reader.

Models trained on scientific writing reach for LaTeX when they write numbers
with units: `$250\\text{--}800\\text{ Wh/kg}$`, `$9\\times$`. The frontend
renders Markdown without a math plugin, so the reader sees the raw commands.
The formatter prompt asks for plain text, but a prompt is a request, not a
guarantee, so this converts whatever still slips through.

It must not touch currency. A finance report is full of `$494.00`, and a line
like "between $40 and $50" contains a `$...$` span. Only spans whose content
includes a backslash command are treated as math.
"""

import re

# Appended to every prompt that writes the final report. Without it the writer
# pads thin research with its own knowledge: in one run the finance analyst
# produced ~4,900 characters of confident analysis from ~500 characters of
# verified data, because the news feed was down. Unsourced figures in a report
# that lists its sources are worse than an admitted gap.
# (No curly braces in here: this text goes into a prompt template.)
GROUNDING_RULES = (
    "\n\nGROUNDING RULES:\n"
    "- Use only facts, figures and claims present in the data provided. Do not add "
    "numbers, dates or claims from your own knowledge.\n"
    "- If the question asks about something the data does not cover, say plainly that "
    "it was not available rather than estimating it.\n"
    "- Keep source URLs next to the claims they support.\n"
    "- Write numbers and units as plain text. Never use LaTeX or $...$ math notation."
)

# `$...$` on one line, containing at least one `\command`.
_INLINE_MATH = re.compile(r"\$([^$\n]*\\[A-Za-z]+[^$\n]*)\$")

_COMMANDS = {
    r"\times": "×",
    r"\cdot": "·",
    r"\approx": "≈",
    r"\sim": "~",
    r"\pm": "±",
    r"\leq": "≤",
    r"\le": "≤",
    r"\geq": "≥",
    r"\ge": "≥",
    r"\to": "→",
    r"\rightarrow": "→",
    r"\degree": "°",
    r"\circ": "°",
    r"\mu": "µ",
    r"\%": "%",
    r"\$": "$",
    r"\,": " ",
    r"\;": " ",
    r"\ ": " ",
}

# \text{...}, \mathrm{...}, \textbf{...} and similar: keep the content.
_WRAPPERS = re.compile(r"\\(?:text|mathrm|textrm|textbf|mathbf|operatorname)\{([^{}]*)\}")


def _plain(math: str) -> str:
    text = _WRAPPERS.sub(r"\1", math)
    # Longest first, so \leq is not consumed as \le followed by "q".
    for command in sorted(_COMMANDS, key=len, reverse=True):
        text = text.replace(command, _COMMANDS[command])
    text = text.replace("--", "–")
    text = re.sub(r"\\[A-Za-z]+", "", text)   # any command still unknown
    text = text.replace("{", "").replace("}", "")
    return re.sub(r"\s{2,}", " ", text).strip()


def clean_math(text: str) -> str:
    """Replace inline LaTeX math with readable plain text; leave the rest alone."""
    if not text or "\\" not in text:
        return text
    return _INLINE_MATH.sub(lambda m: _plain(m.group(1)), text)
