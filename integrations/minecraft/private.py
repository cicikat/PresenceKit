"""Start only from the server shell, under the backend account. Never from HTTP."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from core.activity.minecraft_settings import settings, offline_uuid, token_file, initialize_token
from core.config_loader import get_config
from core.safe_write import safe_write_json


def whitelist(cfg):
    if not (cfg.host == "world" and cfg.version == "1.21.1" and cfg.port == 25565
            and cfg.auth == "offline" and cfg.owner_name and cfg.username):
        raise ValueError("Save the private world preset and both exact player names in the admin panel first.")
    return [{"name": n, "uuid": offline_uuid(n)} for n in (cfg.owner_name, cfg.username)]


def main():
    os.chdir(HERE.parents[1])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--accept-eula", action="store_true",
                        help="Read https://www.minecraft.net/eula and explicitly accept before starting")
    args = parser.parse_args()
    if not args.accept_eula:
        parser.error("No server started. Read https://www.minecraft.net/eula first.")
    if not hasattr(os, "getuid") or os.getuid() == 0:
        parser.error("Run as the non-root Linux service user with Docker access.")
    cfg = settings(get_config())
    players = whitelist(cfg)
    initialize_token()
    player_file = token_file().resolve().with_name(".env.minecraft.players.json")
    if not safe_write_json(player_file, players, keep_bak=False):
        raise OSError("Cannot prepare allowlist")
    env = dict(os.environ, MC_EULA="TRUE", MC_SERVICE_UID=str(os.getuid()), MC_SERVICE_GID=str(os.getgid()),
               MC_LEVEL=cfg.world_id, MC_PLAYERS_FILE=str(player_file),
               MINECRAFT_BRIDGE_TOKEN_FILE=str(token_file().resolve()))
    subprocess.run(["docker", "compose", "-f", str(HERE / "compose.yaml"), "-f",
                    str(HERE / "compose.private.yaml"), "up", "-d", "--build", "--force-recreate", "--wait"],
                   env=env, check=True)


if __name__ == "__main__":
    main()
