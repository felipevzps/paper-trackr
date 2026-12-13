"""Private SciTLDR preferences, separate from email and library state."""
import argparse
import json
import sys

from paper_trackr.config.global_settings import CONFIG_DIR, write_private
from .worker import DEFAULTS, validate

SETTINGS = CONFIG_DIR / "summaries.json"


def add_options(parser):
    group = parser.add_argument_group("local summaries")
    group.add_argument("--tldr", action=argparse.BooleanOptionalAction,
                       default=argparse.SUPPRESS, help="enable or disable SciTLDR summaries")
    for key, default in DEFAULTS.items():
        choices = {"device": ("auto", "cpu", "cuda"), "model": ("scitldr",)}.get(key)
        group.add_argument("--tldr-" + key.replace("_", "-"), type=type(default),
                           choices=choices, default=argparse.SUPPRESS,
                           help=f"SciTLDR {key.replace('_', ' ')} (default {default})")


def overrides(args):
    return {key.removeprefix("tldr_"): value for key, value in vars(args).items()
            if key == "tldr" or key.startswith("tldr_")}


def load():
    try:
        raw = SETTINGS.read_text(encoding="utf-8")
    except FileNotFoundError:
        return False, DEFAULTS.copy()
    data = json.loads(raw)
    if not isinstance(data, dict) or type(data.get("tldr")) is not bool:
        raise ValueError("Invalid summary settings")
    enabled = data.pop("tldr")
    return enabled, validate(data)


def resolve(args, parser, *, save=False):
    changes = overrides(args)
    try:
        enabled, options = load()
    except (ValueError, OSError, RecursionError):
        if save:
            parser.error("Cannot read summaries.json. Preserve and inspect it before configuring summaries.")
        print("Cannot read summaries.json. Using built-in defaults with summaries off unless requested.",
              file=sys.stderr)
        enabled, options = False, DEFAULTS.copy()
    enabled = changes.pop("tldr", enabled)
    try:
        options = validate({**options, **changes})
    except ValueError as error:
        parser.error(str(error))
    if save:
        try:
            write_private(SETTINGS, json.dumps({"tldr": enabled, **options}, indent=2) + "\n")
        except (SystemExit, OSError):
            parser.error("Cannot save summary settings. Check private directory permissions.")
        print("SciTLDR summaries " + ("enabled." if enabled else "disabled."))
    return options if enabled else None
