"""Start a local Windows world or a Linux private server."""
import argparse
import os
from pathlib import Path
import secrets
import subprocess
from urllib.parse import urlsplit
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


def launch(cfg, *, uid, gid):
    players = whitelist(cfg)
    initialize_token()
    player_file = token_file().resolve().with_name(".env.minecraft.players.json")
    if not safe_write_json(player_file, players, keep_bak=False):
        raise OSError("Cannot prepare allowlist")
    env = dict(os.environ, MC_EULA="TRUE", MC_SERVICE_UID=str(uid), MC_SERVICE_GID=str(gid),
               MC_MODE=cfg.game_mode, MC_DIFFICULTY=cfg.difficulty,
               MC_PVP=str(cfg.pvp).lower(), MC_FORCE_GAMEMODE=str(cfg.force_gamemode).lower(),
               MC_GENERATE_STRUCTURES=str(cfg.generate_structures).lower(),
               MC_LEVEL_TYPE="minecraft:" + cfg.level_type,
               # The shared server.properties may still contain the previous world's seed.
               MC_SEED=cfg.seed.strip() or str(secrets.randbits(63)),
               MC_LEVEL=cfg.world_id, MC_PLAYERS_FILE=str(player_file),
               MINECRAFT_BRIDGE_PORT=str(urlsplit(cfg.bridge_url).port),
               MINECRAFT_BRIDGE_TOKEN_FILE=str(token_file().resolve()))
    subprocess.run(["docker", "compose", "-f", str(HERE / "compose.yaml"), "-f",
                    str(HERE / "compose.private.yaml"), "up", "-d", "--build", "--force-recreate", "--wait"],
                   env=env, check=True)


def local():
    cfg = settings(get_config())
    if not cfg.enabled:
        raise ValueError("请先在管理面板启用 Minecraft 并保存。")
    try:
        whitelist(cfg)
    except ValueError:
        raise ValueError("请点「填入双人私服设置」，填写你的 Java 玩家名和不同的角色账号名，再保存。") from None
    if urlsplit(cfg.bridge_url).hostname == "::1":
        raise ValueError("请在面板把桥地址改为 http://127.0.0.1:3210 后保存。")
    for cmd in (["docker", "compose", "version"], ["docker", "info", "--format", "{{.OSType}}"]):
        result = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
        if result.returncode or (cmd[1] == "info" and result.stdout.strip() != "linux"):
            raise ValueError("请启动 Docker Desktop，切换到 Linux 容器并等待引擎就绪。")
    print(f"本机双人私服 · Java {cfg.version} · 存档 {cfg.world_id}")
    print(f"{cfg.game_mode} · {cfg.difficulty} · PVP {'开' if cfg.pvp else '关'} · 新档地形 {cfg.level_type}")
    print(f"玩家 {cfg.owner_name}  /  角色 {cfg.username}")
    print("将启动或重建本机私服与桥，已有连接会断开。离线私服仅供本人在可信电脑使用。")
    print("请阅读 https://www.minecraft.net/eula")
    if input("同意 Minecraft EULA 并启动请输入 YES，其他输入退出：").strip() != "YES":
        print("已取消。")
        return
    launch(cfg, uid=1000, gid=1000)
    print("服务就绪。用 Java 1.21.1 多人游戏直连 127.0.0.1:25565。")
    print("在管理面板选择要一起玩的角色，检查桥接连接，然后点「开始共玩并连接」。")


def main():
    os.chdir(HERE.parents[1])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--accept-eula", action="store_true",
                        help="Read https://www.minecraft.net/eula and explicitly accept before starting")
    args = parser.parse_args()
    if os.name == "nt" and not args.accept_eula:
        try:
            local()
        except FileNotFoundError:
            parser.error("未找到 Docker Desktop 或项目文件，请检查安装。")
        except subprocess.CalledProcessError:
            parser.error("启动失败。请查看上方 Docker 报错，检查网络和端口占用。")
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
        return
    if not args.accept_eula:
        parser.error("No server started. Read https://www.minecraft.net/eula first.")
    if not hasattr(os, "getuid") or os.getuid() == 0:
        parser.error("Run as the non-root Linux service user with Docker access.")
    launch(settings(get_config()), uid=os.getuid(), gid=os.getgid())


if __name__ == "__main__":
    main()
