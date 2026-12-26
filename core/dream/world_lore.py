"""Bounded, literal worldbook expansion for explicitly reviewed casts."""
from pydantic import BaseModel, ConfigDict, Field


class LorePolicy(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    version: int = Field(ge=1, le=1)
    budget: int = Field(ge=1, le=6000)
    depth: int = Field(ge=0, le=4)
    limit: int = Field(ge=1, le=64)


class ReviewedLore(list):
    """Attach runtime-only rules without changing legacy YAML entries."""

    def __init__(self, entries, policy, residents, texts):
        super().__init__(entries)
        self.policy = policy
        self.residents = residents
        self.texts = texts

    def match(self, message, history):
        frontier = [message, *(row.get("content") for row in (history or [])[-5:]), *self.residents]
        remaining = self.policy.budget
        seen = set(self.residents)
        selected = set()
        pending = list(range(len(self)))
        for _ in range(self.policy.depth + 1):
            sources = [s.lower() for s in frontier if isinstance(s, str) and s]
            if not sources or not pending or not remaining or len(selected) >= self.policy.limit:
                break
            frontier, waiting = [], []
            for index in pending:
                text = self.texts[index]
                if text in seen or len(text) > remaining:
                    continue
                if not any(key.lower() in source for key in self[index]["keywords"] for source in sources):
                    waiting.append(index)
                    continue
                remaining -= len(text)
                seen.add(text)
                selected.add(index)
                frontier.append(text)
                if len(selected) >= self.policy.limit:
                    break
            pending = waiting
        # Cast.render has already sorted by insertion order. Preserve ties across waves.
        return [row["content"] for i, row in enumerate(self) if i in selected]
