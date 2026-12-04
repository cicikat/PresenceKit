"""QQ voice payload delivery with AMR conversion fallback."""
import base64
import logging

logger = logging.getLogger(__name__)

async def send_voice(target_id: str, audio_bytes: bytes, is_group: bool = False):
    """
    将音频 bytes 通过 NapCat 以语音消息形式发送（OneBot 11 record 段）。

    参数：
        target_id   — 私聊时为 user_id，群聊时为 group_id
        audio_bytes — synthesize() 返回的 wav bytes
        is_group    — True=群聊，False=私聊
    """
    from core import qq_adapter
    import subprocess, tempfile, os
    wav_path = amr_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            f.write(audio_bytes)
            wav_path = f.name
        amr_path = wav_path.replace(".wav", ".amr")
        subprocess.run(
            ["ffmpeg", "-y", "-i", wav_path, "-ar", "8000", "-ab", "12.2k", "-ac", "1", amr_path],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True
        )
        with open(amr_path, "rb") as converted_audio:
            b64 = base64.b64encode(converted_audio.read()).decode("ascii")
        await qq_adapter.send_record(target_id, f"base64://{b64}", is_group)
    except Exception as error:
        logger.warning("[voice_adapter] ffmpeg/AMR path failed, falling back to base64 wav: %s", error)
        b64 = base64.b64encode(audio_bytes).decode("ascii")
        await qq_adapter.send_record(target_id, f"base64://{b64}", is_group)
    finally:
        for path in (wav_path, amr_path):
            if path:
                try:
                    os.unlink(path)
                except OSError as error:
                    logger.debug("[voice_adapter] temp cleanup failed for %s: %s", path, error)
