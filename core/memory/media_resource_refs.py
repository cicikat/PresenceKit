"""Unified multimodal resource references (batch 06, section 20 / D3).

A memory of a photo / recording / sensor signal must not degenerate
into a bare text summary.  This module is the normalisation layer
between what already exists -

- the ledger-safe media projection ``media_processor._media_ref``
  (``{kind, filename, sha256?, availability}``) stored on events as
  ``media_refs_json``, and
- the permission-scoped resolver ``core/chat_media.py``
  (``resolve_chat_media`` / ``is_live_media_digest``), which decides
  whether a digest is still visible to a given (uid, char_id) -

and the work-order reference shape: a traceable pointer to the
original resource, with the model-derived description kept in a
separate block that carries its extractor, version, confidence and
verification status.  No new resource store is created and no stored
format changes: legacy refs map in with missing fields as None.

Two hard rules live here:

1. Permission is re-checked at read time.  ``resolve_resource_ref``
   asks whether the original resource is still live for the scope;
   when it is not, the derived description is withheld - memory may
   not bypass the resource's own permissions.
2. Sensor inferences are not facts.  A raw reading is an observation;
   a label like "sensitivity" is an inference that must carry data
   quality, an individual baseline reference, a time window and an
   uncertainty statement, and its status is permanently
   ``inferred_unverified``.  ``inference_as_fact`` refuses promotion.
"""
from __future__ import annotations

from typing import Any, Callable

REF_FIELDS = (
    "resource_id", "modality", "created_at", "source_message_id",
    "character_id", "space_id", "locator", "raw", "derived",
    "user_confirmed", "sensitivity",
)


def build_resource_ref(*, resource_id: str, modality: str,
                       created_at: str = "", source_message_id: str = "",
                       character_id: str = "", space_id: str | None = None,
                       locator: dict | None = None,
                       raw: dict | None = None,
                       derived: dict | None = None,
                       user_confirmed: bool = False,
                       sensitivity: str = "normal") -> dict[str, Any]:
    """Assemble a unified reference; raw and derived stay apart."""
    derived_block = None
    if derived:
        derived_block = {
            "description": str(derived.get("description") or ""),
            "extractor_model": derived.get("extractor_model"),
            "extractor_version": derived.get("extractor_version"),
            "confidence": derived.get("confidence"),
            # A model description is a derivation, not the resource:
            # unverified until the user confirms it.
            "status": "user_confirmed" if user_confirmed
                      else "inferred_unverified",
        }
    return {
        "resource_id": str(resource_id or ""),
        "modality": str(modality or ""),
        "created_at": created_at or None,
        "source_message_id": source_message_id or None,
        "character_id": character_id or None,
        "space_id": space_id,
        "locator": dict(locator) if locator else None,
        "raw": dict(raw) if raw else {},
        "derived": derived_block,
        "user_confirmed": bool(user_confirmed),
        "sensitivity": sensitivity or "normal",
    }


def ref_from_event_media_ref(media_ref: dict, *,
                             source_message_id: str = "",
                             character_id: str = "",
                             space_id: str | None = None,
                             created_at: str = "",
                             description: str | None = None,
                             extractor_model: str | None = None,
                             extractor_version: str | None = None,
                             confidence: float | None = None,
                             user_confirmed: bool = False) -> dict[str, Any]:
    """Project a legacy event ``media_ref`` into the unified shape.

    The resource id is the content digest when one exists (that is
    what the permission resolver keys on); otherwise the filename is
    the only stable identifier the legacy ref carries.
    """
    media_ref = media_ref or {}
    sha = media_ref.get("sha256") or None
    raw = {
        "kind": media_ref.get("kind"),
        "filename": media_ref.get("filename"),
        "sha256": sha,
        "availability": media_ref.get("availability"),
    }
    derived = None
    if description is not None:
        derived = {
            "description": description,
            "extractor_model": extractor_model,
            "extractor_version": extractor_version,
            "confidence": confidence,
        }
    return build_resource_ref(
        resource_id=sha or str(media_ref.get("filename") or ""),
        modality=str(media_ref.get("kind") or ""),
        created_at=created_at,
        source_message_id=source_message_id,
        character_id=character_id,
        space_id=space_id,
        raw=raw,
        derived=derived,
        user_confirmed=user_confirmed,
    )


def _default_live_check(digest: str, *, uid: str, char_id: str) -> bool:
    from core.chat_media import resolve_chat_media
    try:
        resolve_chat_media(digest, uid=uid, char_id=char_id)
        return True
    except Exception:
        return False


def resolve_resource_ref(ref: dict, *, uid: str, char_id: str,
                         space_id: str | None = None,
                         live_check: Callable[[str], bool] | None = None
                         ) -> dict[str, Any]:
    """Re-check the original resource's visibility for this scope.

    Returns the ref plus ``accessible`` / ``reason``.  When the
    resource is no longer live for (uid, char_id) - revoked, deleted
    or never theirs - the derived description is withheld so the
    memory layer cannot leak past the resource's own permissions.
    Refs without a digest fall back to their recorded availability.
    """
    ref = ref or {}
    if ((ref.get("character_id") and ref["character_id"] != char_id) or
            (ref.get("space_id") and ref["space_id"] != space_id)):
        return {**ref, "derived": None, "accessible": False, "reason": "scope_mismatch"}
    raw = ref.get("raw") or {}
    if raw.get("availability") in {"revoked", "deleted", "unavailable", "expired"}:
        return {**ref, "derived": None, "accessible": False, "reason": "resource_revoked"}
    digest = raw.get("sha256")
    if digest:
        check = live_check or _default_live_check
        try:
            live = bool(check(str(digest))) if live_check else bool(check(str(digest), uid=uid, char_id=char_id))
        except Exception:
            live = False
        if not live:
            return {**ref, "derived": None, "accessible": False,
                    "reason": "not_live_for_scope"}
        return {**ref, "accessible": True, "reason": "live_for_scope"}
    # Historical availability alone is not an ownership proof.
    if raw.get("availability") == "available":
        return {**ref, "derived": None, "accessible": False, "reason": "unverifiable_legacy_ref"}
    return {**ref, "derived": None, "accessible": False,
            "reason": "recorded_unavailable"}


def evidence_accessible(refs, *, uid, char_id):
    return all(resolve_resource_ref(ref_from_event_media_ref(ref, character_id=char_id),
        uid=uid, char_id=char_id)["accessible"] for ref in refs
        if ref.get("kind") in {"image", "audio", "video", "file"})


# ── sensor observations vs inferences ───────────────────────────────

def build_sensor_observation(*, sensor: str, value: Any, unit: str = "",
                             observed_at: str = "",
                             source_message_id: str = "",
                             data_quality: str = "") -> dict[str, Any]:
    """A raw sensor reading: an observation, nothing more."""
    return {
        "kind": "observation",
        "sensor": str(sensor or ""),
        "value": value,
        "unit": unit,
        "observed_at": observed_at or None,
        "source_message_id": source_message_id or None,
        "data_quality": data_quality or None,
        "status": "observed",
    }


def build_sensor_inference(*, sensor: str, label: str,
                           basis_observation_ids: list | None,
                           data_quality: str, baseline_ref: str,
                           time_window: str, uncertainty: str,
                           model: str, model_version: str,
                           confidence: float | None) -> dict[str, Any]:
    """A model inference over sensor observations.

    Refuses to exist without its uncertainty context: data quality,
    an individual baseline reference, a time window and an
    uncertainty statement are all mandatory, and the status is
    permanently ``inferred_unverified``.
    """
    missing = [name for name, val in (
        ("data_quality", data_quality), ("baseline_ref", baseline_ref),
        ("time_window", time_window), ("uncertainty", uncertainty),
    ) if not str(val or "").strip()]
    if missing:
        raise ValueError(
            "sensor inference requires uncertainty context: "
            + ", ".join(missing))
    return {
        "kind": "inference",
        "sensor": str(sensor or ""),
        "label": str(label or ""),
        "basis_observation_ids": list(basis_observation_ids or []),
        "data_quality": data_quality,
        "baseline_ref": baseline_ref,
        "time_window": time_window,
        "uncertainty": uncertainty,
        "model": model,
        "model_version": model_version,
        "confidence": confidence,
        "status": "inferred_unverified",
    }


def inference_as_fact(inference: dict) -> dict:
    """Sensor inferences may never be promoted to confirmed facts."""
    raise ValueError(
        "sensor inference (status=inferred_unverified) cannot be "
        "written as a confirmed fact; it needs user confirmation or "
        "an authoritative measurement first")
