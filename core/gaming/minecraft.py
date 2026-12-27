"""Composition boundary for the built-in Minecraft worker. No worker imports at module load."""


def install():
    from core.activity.minecraft import install_service
    return install_service()


def skills():
    from core.activity.minecraft_companion import SURVIVAL
    return frozenset({"follow", "stop", "return", "pickup", "retrieve_chest",
                      "defend", "say", "collect_iron", "approach", "accompany",
                      "protect", "build_house", *SURVIVAL})


def deliver(*args):
    from core.activity.minecraft_proactive import deliver as send
    return send(*args)
