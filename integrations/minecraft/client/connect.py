"""Use an existing SSH host entry to tunnel the game and sync validated Figura packs."""
import argparse
import base64
import hashlib
import json
from zipfile import BadZipFile, ZipFile
import os
from pathlib import Path
import re
import shlex
import socket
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
LEASE = re.compile(r"[0-9a-f-]{36}\n[0-9a-f-]{36}\n(?:-|[0-9a-f]{64})\n(?:-|[0-9a-f]{64})\n[0-9a-f]{32}(?:\n[\w ·-]{1,32})?")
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
        if lease and not header.get("display_name"):
            lease = "\n".join(lease.splitlines()[:5])
        send(writer, lease)
        if lease:
            wanted = receive(reader)
            for k in wanted:
                if k not in lease.splitlines()[2:4] or k == "-":
                    raise ValueError("Unassigned outfit")
                send(writer, export_pack(k))


def sync(key, reader, writer, *, tunnel, game=None):
    from core.activity.minecraft import MinecraftService
    header = {"instance": w.profiles()[key], "catalog": w.catalog(), "display_name": True}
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
    print("Ready. Figura wardrobe connected.", flush=True)
    # The sync script can be newer than the mod actually installed in this instance.
    try:
        with ZipFile(w.instances()[key][1] / "mods" / "presence-wardrobe.jar") as jar:
            names_supported = "presence/mixin/BadgeMixin.class" in jar.namelist()
    except (KeyError, OSError, BadZipFile):
        names_supported = False
    translated = None
    live = w.root() / (key + ".live")
    try:
        while tunnel.poll() is None and (game is None or game.poll() is None):
            ack = recent(key, ".seen", ACK)
            if translated and ack.startswith(translated[0] + "\n"):
                ack = translated[1] + ack[64:]
            send(writer, {"ack": ack})
            translated = None
            lease = receive(reader)
            if lease:
                if not LEASE.fullmatch(lease):
                    raise ValueError("Invalid lease")
                keys = lease.splitlines()[2:4]
                missing = [k for k in keys if k != "-" and not (w.root() / "avatars" / k).is_dir()]
                send(writer, missing)
                for k in missing:
                    import_pack(k, receive(reader))
                if not names_supported and len(lease.splitlines()) == 6:
                    original = lease
                    lease = lease.rsplit("\n", 1)[0]
                    translated = (hashlib.sha256(lease.encode()).hexdigest(),
                                  hashlib.sha256(original.encode()).hexdigest())
                if not safe_write_text(live, lease):
                    raise OSError("Failed to update client")
            else:
                live.unlink(missing_ok=True)
            time.sleep(2)
    finally:
        live.unlink(missing_ok=True)


def ssh_target(requested, config):
    """A local profile applies only to its own host. Never pass its key to arbitrary targets."""
    host = requested or config.get("host", "")
    if not host or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@-]*", host):
        raise ValueError("Invalid SSH host alias")
    options = ["ssh", "-T", "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=15",
               "-o", "ServerAliveCountMax=3", "-o", "ExitOnForwardFailure=yes"]
    if host in (config.get("host"), config.get("alias"), config.get("public_host")):
        default = config["host"]
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@-]*", default):
            raise ValueError("Invalid SSH profile")
        if host == config.get("public_host"):
            # Both routes lead to the same previously verified machine.
            options += ["-o", "HostKeyAlias=" + default.split("@")[-1]]
        else:
            host = default
        identity = Path(config["identity"]).expanduser()
        if not identity.is_file():
            raise ValueError("SSH identity file is missing. Check userdata/minecraft/connection.json.")
        options += ["-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=yes", "-i", str(identity)]
    return options, host


def check_game(port):
    """Issue a Java edition server-list status request, without logging in."""
    with socket.create_connection(("127.0.0.1", port), timeout=2) as client:
        # Protocol 767 (1.21.1), next state 1 (status), then packet 0.
        packet = b"\x00\xff\x05\x09localhost\x63\xdd\x01"
        client.sendall(bytes([len(packet)]) + packet + b"\x01\x00")
        with client.makefile("rb") as stream:
            def varint():
                number = 0
                for shift in range(0, 35, 7):
                    byte = stream.read(1)
                    if not byte:
                        raise ConnectionError("No server-list response")
                    number |= (byte[0] & 127) << shift
                    if byte[0] < 128:
                        return number
                raise ValueError("Invalid status packet")
            length = varint()
            if not 3 <= length <= 1024 * 1024 or varint() != 0:
                raise ValueError("Invalid Minecraft status")
            size = varint()
            if not 1 <= size <= length:
                raise ValueError("Invalid status length")
            reply = json.loads(stream.read(size))
            if not isinstance(reply, dict) or not isinstance(reply.get("version"), dict):
                raise ValueError("No Minecraft version")
            return reply["version"].get("protocol")


def wait_for_game(tunnel, port):
    deadline = time.monotonic() + 20
    while tunnel.poll() is None:
        try:
            protocol = check_game(port)
        except (OSError, ValueError):
            if time.monotonic() >= deadline:
                raise ConnectionError("SSH is running but Minecraft did not answer on server 127.0.0.1:25565. "
                                      "Check the world container, status queries and SSH forwarding.") from None
            time.sleep(0.7)
            continue
        if tunnel.poll() is None:
            return protocol
    raise ConnectionError("SSH exited before Minecraft replied. Check the SSH message above, "
                          "Tailscale connection and local port availability.")


def wardrobe_command(repo, service=None):
    base = "cd " + shlex.quote(repo) + " || exit 1; "
    helper = ".venv/bin/python integrations/minecraft/client/connect.py --stdio"
    if not service:
        return base + "exec " + helper
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@-]*", service):
        raise ValueError("Invalid service name")
    # Only the paired instance can request the identity of its own systemd unit.
    # stdin carries the wardrobe protocol: sudo must never read a password from it.
    return base + (
        'unit=' + shlex.quote(service) + '; '
        'owner=$(systemctl show "$unit" -p User --value 2>/dev/null); '
        'work=$(systemctl show "$unit" -p WorkingDirectory --value 2>/dev/null); '
        'if [ -n "$owner" ] && [ "$owner" != "$(id -un)" ] && [ "$work" -ef . ] '
        '&& [ "$(id -u "$owner" 2>/dev/null)" -gt 0 ]; then '
        'echo "Figura: using backend service account $owner" >&2; '
        'exec sudo -n -H -u "$owner" -- ' + helper + '; fi; '
        'exec ' + helper
    )


def play(options, host, repo, port, key, service=None, client=None):
    forward = f"127.0.0.1:{port}:127.0.0.1:25565"
    print(f"[1/3] Connecting to {host} via SSH ...", flush=True)
    with subprocess.Popen([*options, "-N", "-L", forward, host], stdin=subprocess.DEVNULL) as tunnel:
        try:
            protocol = wait_for_game(tunnel, port)
            if client and protocol != 767:
                raise ConnectionError("Expected a Java 1.21.1 server. Offline launch cancelled.")
            print(f"[2/3] Minecraft responded. Join 127.0.0.1:{port}. Keep this window open.", flush=True)
            if protocol != 767:
                print("Warning: the server did not report Java 1.21.1 protocol 767.")
            game = client.launch() if client else None
            if key:
                print("[3/3] Connecting Figura wardrobe ...", flush=True)
                command = wardrobe_command(repo, service)
                with subprocess.Popen([*options, host, command], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
                    try:
                        sync(key, proc.stdout, proc.stdin, tunnel=tunnel, game=game)
                    except (EOFError, ValueError, OSError, KeyError, RuntimeError) as exc:
                        if tunnel.poll() is None:
                            print(f"Wardrobe unavailable ({type(exc).__name__}). Game tunnel remains open. "
                                  "Check the remote repo, Python environment and write access.", flush=True)
                    finally:
                        proc.terminate()
            else:
                print("[3/3] Game only. No Figura sync.", flush=True)
            if game is not None:
                while tunnel.poll() is None:
                    result = game.poll()
                    if result == 0:
                        return
                    if result is not None:
                        raise RuntimeError(f"Minecraft exited ({result}). Check {client.game / 'logs/latest.log'}")
                    time.sleep(1)
            tunnel.wait()
            raise ConnectionError("The game tunnel disconnected. Reopen connect.cmd to reconnect.")
        finally:
            tunnel.terminate()


def main():
    os.chdir(HERE.parents[2])
    parser = argparse.ArgumentParser()
    parser.add_argument("--stdio", action="store_true")
    parser.add_argument("--host", help="SSH config alias")
    parser.add_argument("--repo", default="/opt/presencekit")
    parser.add_argument("--instance")
    parser.add_argument("--game-only", action="store_true")
    parser.add_argument("--offline", action="store_true", help="Launch the installed Windows Fabric client")
    parser.add_argument("--check", action="store_true", help="Validate offline launch without SSH or gameplay")
    parser.add_argument("--player", help="Your whitelisted Java name for offline play")
    parser.add_argument("--local-port", type=int, default=25565)
    args = parser.parse_args()
    if args.stdio:
        try:
            serve(sys.stdin.buffer, sys.stdout.buffer)
        except EOFError:
            return
        return
    if not 1024 <= args.local_port <= 65535:
        parser.error("Invalid local port")
    if (args.check or args.player) and not args.offline:
        parser.error("--check and --player require --offline")
    client = None
    if args.offline:
        from integrations.minecraft.client import offline
        args.instance, client = offline.prepare(Path(os.environ["APPDATA"]) / ".minecraft", w.instances(),
                                                args.instance, args.player, args.local_port, offline.java21())
        if args.check:
            client.check()
            print("Java and Fabric entry point OK. No connection attempted.")
            return
    profile = w.read_json(w.root() / "connection.json")
    target = args.host or profile.get("host") or input("SSH host alias: ").strip()
    options, host = ssh_target(target, profile)
    key = None
    if not args.game_only:
        try:
            w.scan()
            devices = [k for k in w.instances() if w.profiles()[k]["installed"]]
            if devices:
                key = args.instance or (devices[0] if len(devices) == 1 else input(str(devices) + " instance: "))
                if key not in devices:
                    parser.error("Unknown instance")
        except (ValueError, OSError):
            print("Local wardrobe scan failed. Continuing in game-only mode.")
    paired = host in (profile.get("host"), profile.get("public_host"))
    service = profile.get("service") if paired and args.repo == "/opt/presencekit" else None
    play(options, host, args.repo, args.local_port, key, service, client)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Disconnected.")
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from None
