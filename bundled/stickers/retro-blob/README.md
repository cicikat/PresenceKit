# Retro Noto Blob stickers

30 original, unmodified 128 × 128 transparent PNGs from [Google Noto Emoji at commit 191f7be](https://github.com/googlefonts/noto-emoji/tree/191f7be36407b2bc683f4fbfa17c2dfd60ad10f2/png/128). These are a curated set of retro expressions, not a popularity ranking. The upstream [README](https://github.com/googlefonts/noto-emoji/blob/191f7be36407b2bc683f4fbfa17c2dfd60ad10f2/README.md) assigns most images to Apache-2.0. No font files, flags, nor other third-party assets are included. The original [Apache-2.0 LICENSE](https://github.com/googlefonts/noto-emoji/blob/191f7be36407b2bc683f4fbfa17c2dfd60ad10f2/LICENSE) is provided here and is copied to the installed sticker catalog. Image inventory and upstream Git blob hashes are in `manifest.json`. The Chinese tags and descriptions in the manifest are offline human-curated metadata, not provider results.

Stop the target instance before importing; choose a new role pack to keep this material separate from uploads. From the repository:

```sh
python scripts/import_retro_blob_stickers.py --project-root /path/to/installation --pack retro-blob
python scripts/import_retro_blob_stickers.py --project-root /path/to/installation --pack retro-blob --apply
```

The first command previews only. The second uses local labels and makes **no model calls**. Omit `--pack` to import into the shared pool. For a new role pack, bind `retro-blob` under the existing character asset settings to prefer it for that character. The existing asset inventory and deletion controls can manage imported images. A rerun with the same options does not overwrite images or tags. If capture/backup is needed, keep the accompanying `userdata/assets/sticker_catalog` data and the supplied license together with the PNGs.

To classify instead, add `--model-labels --char-id <character>` to the apply command for a fresh pool. This explicitly sends 30 public sticker images (no conversation) through the configured vision-capable `role_helper`, at most one short request per not-yet-labeled image. The model's one-line contract is `B01|标签1,标签2|短描述`. No main-model fallback; if a response cannot be obtained or validated, the new changes are not started. The helper presets and provider must support image inputs. Already saved labels are reused on reruns; use a fresh pack to compare model labels with the offline ones.
