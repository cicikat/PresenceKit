package presence.mixin;

import java.util.UUID;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Coerce;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;
import presence.Wardrobe;

/** Figura 0.1.6 decorates chat, player list and world labels at this common boundary. */
@Mixin(targets = "org.figuramc.figura.avatar.Badges", remap = false)
abstract class BadgeMixin {
    @Inject(method = "appendBadges", at = @At("HEAD"), cancellable = true)
    private static void presenceName(@Coerce Object original, UUID id, boolean enabled,
                                     CallbackInfoReturnable<Object> result) {
        String name = Wardrobe.displayName(id);
        if (name == null) return;
        Object label = original;
        if (!name.isEmpty()) {
            try {
                // Text.literal in the pinned 1.21.1 intermediary namespace, never interpreted as JSON.
                label = Class.forName("net.minecraft.class_2561")
                    .getMethod("method_43470", String.class).invoke(null, name);
            } catch (ReflectiveOperationException ignored) {
                // Retain the original name without badges if mappings change.
            }
        }
        result.setReturnValue(label);
    }
}
