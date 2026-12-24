"""Use an existing SSH host entry to tunnel the game and sync validated Figura packs."""
import argparse
import base64
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from core.activity import minecraft_wardrobe as w
from core.safe_write import safe_write_json, safe_write_text

INSTANCE = re.compile(r"[0-9a-f]{16}")
PACK = re.compile(r"[0-9a-f]{64}")
LEASE = re.compile(r"[0-9a-f-]{36}\n[0-9a-f-]{36}\n(?:-|[0-9a-f]{64})\n(?:-|[0-9a-f]{64})\n[0-9a-f]{32}")
ACK = re.compile(r"(?:-|[0-9a-f]{64})\n(?:waiting_for_players|loading|loaded|load_failed)")


def send(stream, data):
    stream.write(json.dumps(data).encode("ascii") + b"\n")
    stream.flush()


def receive(stream):
    line = stream.readline(24 * 1024 * 1024)
    if not line:
        raise EOFError("SSH tunnel closed")
    if not line.endswith(b"\n"):
        raise ValueError("Packet too large")
    return json.loads(line)


def export_pack(key):
    if not PACK.fullmatch(key):
        raise ValueError("Invalid outfit")
    folder = w.root() / "avatars" / key
    if w.import_pack(folder) != key:
        raise ValueError("Outfit changed")
    return {file.name: base64.b64encode(file.read_bytes()).decode("ascii") for file in folder.iterdir()}


def import_pack(key, files):
    if not PACK.fullmatch(key) or len(files) > 64:
        raise ValueError("Invalid pack")
    with tempfile.TemporaryDirectory() as stage:
        for name, value in files.items():
            if not re.fullmatch(r"[\w .-]{1,120}\.(?:png|bbmodel|lua|json)", name) or Path(name).is_reserved():
                raise ValueError("Invalid file name")
            with (Path(stage) / name).open("xb") as stream:
                stream.write(base64.b64decode(value, validate=True))
        if w.import_pack(Path(stage)) != key:
            raise ValueError("Content mismatch")


def recent(key, suffix, pattern):
    file = w.root() / (key + suffix)
    if file.is_file() and file.stat().st_size < 512 and abs(time.time() - file.stat().st_mtime) < 10:
        data = file.read_text("utf-8")
        if pattern.fullmatch(data):
            return data
    return ""


def serve(reader, writer):
    header = receive(reader)
    device = header["instance"]
    key = device["id"]
    if not INSTANCE.fullmatch(key) or len(header["catalog"]) > 128:
        raise ValueError("Invalid wardrobe")
    remote = w.read_json(w.root() / "remote-instances.json")
    remote[key] = {"id": key, "installed": bool(device["installed"]), "name": str(device["name"])[:80], "remote": True}
    names = w.catalog()
    missing = [k for k in header["catalog"] if PACK.fullmatch(k) and not (w.root() / "avatars" / k).is_dir()]
    send(writer, missing)
    for k in missing:
        import_pack(k, receive(reader))
    for k, name in header["catalog"].items():
        if not PACK.fullmatch(k):
            raise ValueError("Invalid outfit id")
        names[k] = str(name)[:80]
    if not safe_write_json(w.root() / "catalog.json", names) or not safe_write_json(w.root() / "remote-instances.json", remote):
        raise OSError("Cannot update remote wardrobe")
    # Preserve a saved pairing only for the same active character. Never overwrite server choices.
    if header.get("choice"):
        from core.activity.minecraft import MinecraftService
        uid, char_id = MinecraftService().principal()
        if char_id == header.get("character") and key not in w.view(uid, char_id)["choices"]:
            choice = w.Choice.model_validate(header["choice"])
            if choice.instance == key:
                w.save(uid, char_id, choice)
    send(writer, "ready")
    while True:
        msg = receive(reader)
        ack = msg.get("ack", "")
        if ACK.fullmatch(ack):
            safe_write_text(w.root() / (key + ".seen"), ack)
        lease = recent(key, ".live", LEASE)
        send(writer, lease)
        if lease:
            wanted = receive(reader)
            for k in wanted:
                if k not in lease.splitlines()[2:4] or k == "-":
                    raise ValueError("Unassigned outfit")
                send(writer, export_pack(k))


def sync(key, reader, writer):
    from core.activity.minecraft import MinecraftService
    header = {"instance": w.profiles()[key], "catalog": w.catalog()}
    try:
        uid, char_id = MinecraftService().principal()
        header.update(character=char_id, choice=w.view(uid, char_id)["choices"].get(key))
    except (ValueError, RuntimeError, OSError):
        pass  # A client-only installation can select outfits on the remote panel.
    send(writer, header)
    for k in receive(reader):
        send(writer, export_pack(k))
    if receive(reader) != "ready":
        raise ValueError("Wardrobe sync failed")
    print("Ready. Join 127.0.0.1:25565 in Minecraft. Keep this window open.", flush=True)
    live = w.root() / (key + ".live")
    try:
        while True:
            send(writer, {"ack": recent(key, ".seen", ACK)})
            lease = receive(reader)
            if lease:
                if not LEASE.fullmatch(lease):
                    raise ValueError("Invalid lease")
                keys = lease.splitlines()[2:4]
                missing = [k for k in keys if k != "-" and not (w.root() / "avatars" / k).is_dir()]
                send(writer, missing)
                for k in missing:
                    import_pack(k, receive(reader))
                if not safe_write_text(live, lease):
                    raise OSError("Failed to update client")
            else:
                live.unlink(missing_ok=True)
            time.sleep(2)
    finally:
        live.unlink(missing_ok=True)


def main():
    os.chdir(HERE.parents[2])
    parser = argparse.ArgumentParser()
    parser.add_argument("--stdio", action="store_true")
    parser.add_argument("--host", help="SSH config alias")
    parser.add_argument("--repo", default="/opt/presencekit")
    parser.add_argument("--instance")
    args = parser.parse_args()
    if args.stdio:
        try:
            serve(sys.stdin.buffer, sys.stdout.buffer)
        except EOFError:
            return
        return
    host = args.host or input("SSH host alias: ").strip()
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@-]*", host):
        parser.error("Invalid SSH host alias")
    w.scan()
    devices = [k for k in w.instances() if w.profiles()[k]["installed"]]
    if not devices:
        parser.error("Run install.cmd first")
    key = args.instance or (devices[0] if len(devices) == 1 else input(str(devices) + " instance: "))
    if key not in devices:
        parser.error("Unknown instance")
    cmd = ["ssh", "-T", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=15",
           "-L", "127.0.0.1:25565:127.0.0.1:25565", host,
           "cd " + shlex.quote(args.repo) + " && .venv/bin/python integrations/minecraft/client/connect.py --stdio"]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            sync(key, proc.stdout, proc.stdin)
        finally:
            proc.terminate()


if __name__ == "__main__":
    main()
