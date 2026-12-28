#!/usr/bin/env python3
"""Assemble a standalone Skill ZIP from the tracked files of a clean checkout."""
from __future__ import annotations

import argparse
import hashlib
import re
import stat
import subprocess
import zipfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
NAME = "character-rig-fx"
INPUTS = ("SKILL.md", "THIRD_PARTY_NOTICES.md", "agents", "assets",
          "references", "scripts", "tests")


def tracked():
    output = subprocess.check_output(["git", "ls-files", "-z", "--", *INPUTS], cwd=ROOT)
    names = sorted(name.decode("utf-8") for name in output.split(b"\0") if name)
    if {name.split("/")[0] for name in names} != set(INPUTS):
        raise ValueError("Use a complete Git checkout, not a source archive.")
    files = {}
    for name in names:
        p = ROOT / name
        if (p.is_symlink() or p.resolve() != p or not p.is_file()
                or p.suffix in {".pyc", ".tmp", ".blend1", ".bak"}
                or any(x.startswith(".") for x in Path(name).parts)):
            raise ValueError(f"Unexpected input: {name}")
        files[name] = p.read_bytes()
    for name, data in files.items():
        if not name.endswith(".md"):
            continue
        for link in re.findall(r'\]\(([^()\n]+)\)', data.decode()):
            url = urlsplit(link)
            if not url.scheme and url.path:
                target = (ROOT / name).parent / unquote(url.path)
                path = target.resolve().relative_to(ROOT).as_posix()
                if path not in files and not any(n.startswith(path + "/") for n in files):
                    raise ValueError(f"Missing link in {name}: {link}")
    return files


def build(target: Path):
    files = tracked()
    target.parent.mkdir(exist_ok=True, parents=True)
    with zipfile.ZipFile(target, mode="x") as archive:
        for name, blob in files.items():
            info = zipfile.ZipInfo(f"{NAME}/{name}", date_time=(2026, 12, 28, 0, 0, 0))
            info.create_system = 3
            mode = 0o755 if name == "scripts/studio.py" else 0o644
            info.external_attr = (stat.S_IFREG | mode) << 16
            archive.writestr(info, blob, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(target) as archive:
        if archive.testzip() or len(archive.namelist()) != len(files):
            raise ValueError("ZIP integrity check failed")
        for name, blob in files.items():
            if archive.read(f"{NAME}/{name}") != blob:
                raise ValueError(f"Round-trip mismatch: {name}")
    print(f"{len(files)} files, {target.stat().st_size} bytes")
    print(hashlib.sha256(target.read_bytes()).hexdigest(), target.name)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("target", type=Path, nargs="?", default=ROOT / "dist" / f"{NAME}.zip")
    build(cli.parse_args().target)
