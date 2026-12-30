#!/usr/bin/env python3
"""Persist build-input provenance in source and binary package control metadata."""
import argparse
import re
from pathlib import Path

FIELD = "Ffmpeg-Input-Fingerprint"
TOKEN = re.compile(r"[a-f0-9]{12}")


def fields(text):
    return dict(line.split(": ", 1) for line in text.splitlines()
                if line and not line[0].isspace() and ": " in line)


def fingerprint(value):
    if not TOKEN.fullmatch(value):
        raise ValueError("Missing or invalid package input fingerprint")
    return value


def add_metadata(path, token):
    fingerprint(token)
    sections = re.split(r"\n[ \t]*\n", path.read_text().rstrip())
    counts = [0, 0]
    for i, section in enumerate(sections):
        parsed = fields(section)
        if parsed.get("Source") == "ffmpeg":
            prefix, index = "XS-", 0
        elif parsed.get("Package") == "ffmpeg":
            prefix, index = "XB-", 1
        else:
            continue
        if any(key.lower() == (prefix + FIELD).lower() for key in parsed):
            raise ValueError("Unexpected pre-existing fingerprint field")
        sections[i] += f"\n{prefix}{FIELD}: {token}"
        counts[index] += 1
    if counts != [1, 1]:
        raise ValueError("Expected one FFmpeg source and binary stanza")
    path.write_text("\n\n".join(sections) + "\n")


def source_metadata(text, version):
    parsed = fields(text)
    if parsed.get("Source") != "ffmpeg" or parsed.get("Version") != version:
        raise ValueError("Unexpected FFmpeg .dsc source/version")
    return fingerprint(parsed.get(FIELD, ""))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["write", "verify-source"])
    parser.add_argument("path", type=Path)
    parser.add_argument("token")
    parser.add_argument("--version")
    args = parser.parse_args()
    if args.action == "write":
        add_metadata(args.path, args.token)
    elif source_metadata(args.path.read_text(), args.version) != fingerprint(args.token):
        raise ValueError("Source package fingerprint differs from build plan")


if __name__ == "__main__":
    main()
