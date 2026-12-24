"""Build a local-only client jar for each compatible launcher instance."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
os.chdir(REPO)
sys.path.insert(0, str(REPO))
from core.activity import minecraft_wardrobe as wardrobe


def compatible(game):
    for jar in (game / "mods").glob("figura-*.jar"):
        with ZipFile(jar) as archive:
            mod = json.loads(archive.read("fabric.mod.json"))
            if mod["id"] == "figura" and mod["version"] == "0.1.6+1.21.1":
                return any((game / "mods").glob("fabric-api-*.jar"))
    return False


def install(key, name, game, build_only):
    out = REPO / "dist" / "minecraft" / key / "presence-wardrobe.jar"
    out.parent.mkdir(parents=True, exist_ok=True)
    config = f"{wardrobe.root().resolve()}\n{key}\n{game.resolve()}\n"
    rebuild = not out.exists() or any((HERE / f).stat().st_mtime > out.stat().st_mtime
                                      for f in ("Wardrobe.java", "BadgeMixin.java", "presence.mixins.json",
                                                "fabric.mod.json", "install.py"))
    if not rebuild:
        with ZipFile(out) as cached:
            rebuild = cached.read("local.txt") != config.encode()
    if rebuild:
        compiler = shutil.which("javac")
        if os.name == "nt":
            jdks = Path(os.environ["ProgramFiles"]) / "Java"
            compiler = next(iter(sorted(jdks.glob("jdk-*/bin/javac.exe"), reverse=True)), compiler)
        if not compiler:
            raise SystemExit("JDK 21+ required")
        libraries = Path(os.environ.get("APPDATA", Path.home())) / ".minecraft" / "libraries"
        mixins = sorted((libraries / "net/fabricmc/sponge-mixin").glob("*/sponge-mixin-*.jar"))
        if not mixins:
            raise SystemExit("Launch the Fabric 1.21.1 profile once to install Sponge Mixin.")
        with tempfile.TemporaryDirectory() as classes:
            subprocess.run([compiler, "--release", "21", "-proc:none", "-classpath", mixins[-1],
                            "-d", classes, HERE / "Wardrobe.java", HERE / "BadgeMixin.java"], check=True)
            with ZipFile(out, "w") as jar:
                jar.write(HERE / "fabric.mod.json", "fabric.mod.json")
                jar.write(HERE / "presence.mixins.json", "presence.mixins.json")
                jar.writestr("local.txt", config)
                for path in Path(classes).rglob("*.class"):
                    jar.write(path, path.relative_to(classes))
    print(name, out, flush=True)
    if not build_only:
        target = game / "mods" / out.name
        if target.exists():
            with ZipFile(target) as existing:
                if json.loads(existing.read("fabric.mod.json"))["id"] != "presence_wardrobe":
                    raise ValueError("Unrelated mod already exists")
        shutil.copyfile(out, target.with_suffix(".jar.tmp"))
        target.with_suffix(".jar.tmp").replace(target)
        print("Installed", target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--build-only", action="store_true")
    parser.add_argument("--instance")
    args = parser.parse_args()
    available = [(key, name, game) for key, (name, game) in wardrobe.instances().items()
                 if (not args.instance or key == args.instance) and compatible(game)]
    if not available:
        raise SystemExit("No matching Fabric 1.21.1 + Figura 0.1.6 instance.")
    print(wardrobe.scan())
    for item in available:
        install(*item, args.build_only)
