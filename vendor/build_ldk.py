# /// script
# requires-python = ">=3.12"
# dependencies = ["tomlkit>=0.13,<1", "build>=1,<2", "setuptools>=80", "wheel>=0.45"]
# ///
"""Build the pinned LDK 0.7 API with refreshed, audited native dependencies."""

import argparse
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import tomlkit

UPSTREAM = "68ab7f417e595f3997dd598ebe070dd5d1b5facf"
VERSION = "0.7.0.post1"
VENDOR = Path(__file__).resolve().parent


def run(*arguments, cwd):
    subprocess.run(arguments, cwd=cwd, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh-lock", action="store_true")
    arguments = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="saturnzap-ldk-") as temporary:
        source = Path(temporary) / "source"
        run("git", "clone", "--quiet", "--no-checkout", "--filter=blob:none",
            "https://github.com/lightningdevkit/ldk-node.git", str(source), cwd=temporary)
        run("git", "checkout", "--quiet", "--detach", UPSTREAM, cwd=source)
        manifest = source / "Cargo.toml"
        document = tomlkit.parse(manifest.read_text())
        document.pop("dev-dependencies", None)
        document.pop("bench", None)
        for target in document.get("target", {}).values():
            target.pop("dev-dependencies", None)
        manifest.write_text(tomlkit.dumps(document))
        bindgen = source / "bindings/uniffi-bindgen"
        for directory, filename in (
            (source, "ldk-node.Cargo.lock"), (bindgen, "uniffi-bindgen.Cargo.lock"),
        ):
            lock = VENDOR / filename
            if arguments.refresh_lock:
                run("cargo", "generate-lockfile", cwd=directory)
                shutil.copyfile(directory / "Cargo.lock", lock)
            else:
                shutil.copyfile(lock, directory / "Cargo.lock")
            run("cargo", "audit", "--file", str(directory / "Cargo.lock"), cwd=source)
        run("cargo", "build", "--locked", "--profile", "release-smaller",
            "--features", "uniffi", cwd=source)
        bindings = source / "bindings/python"
        for filename in ("README.md", "LICENSE-APACHE", "LICENSE-MIT"):
            shutil.copyfile(source / filename, bindings / filename)
        module = bindings / "src/ldk_node"
        run("cargo", "run", "--locked", "--manifest-path", str(bindgen / "Cargo.toml"),
            "--", "generate", "bindings/ldk_node.udl", "--language", "python",
            "-o", str(module), cwd=source)
        extension = "dylib" if platform.system() == "Darwin" else "so"
        shutil.copyfile(source / f"target/release-smaller/libldk_node.{extension}",
                        module / f"libldk_node.{extension}")
        package = bindings / "pyproject.toml"
        metadata = tomlkit.parse(package.read_text())
        metadata["project"]["version"] = VERSION
        package.write_text(tomlkit.dumps(metadata))
        run(sys.executable, "-m", "build", "--wheel", "--no-isolation",
            "--outdir", str(VENDOR), str(bindings), cwd=source)
        if platform.system() == "Linux":
            run(sys.executable, "-m", "wheel", "tags", "--remove",
                "--platform-tag", f"linux_{platform.machine()}",
                str(VENDOR / f"ldk_node-{VERSION}-py3-none-any.whl"), cwd=source)


if __name__ == "__main__":
    main()