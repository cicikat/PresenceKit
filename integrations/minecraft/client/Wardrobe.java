package presence;

import java.io.*;
import java.lang.reflect.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.*;

/** Fabric production (intermediary) names, pinned to 1.21.1 and Figura 0.1.6.
 * Swaps UserData only on client ticks. Never calls loadLocalAvatar, which would
 * change Figura's single local file watcher and put the bot outfit on the owner. */
public final class Wardrobe {
    private static Path root, live, seen;
    private static long next;
    private record Label(UUID id, String text) {}
    private static volatile Label label;

    public static String displayName(UUID id) {
        Label current = label;
        return current != null && current.id.equals(id) ? current.text : null;
    }
    private static Map<UUID, Object> users;
    private static Set<UUID> fetched;
    private static Constructor<?> user;
    private static Method parse, clear, mainAvatar;
    private static final Map<UUID, Slot> slots = new HashMap<>();
    private static final ExecutorService loader = Executors.newSingleThreadExecutor(r -> {
        Thread t = new Thread(r, "Presence wardrobe");
        t.setDaemon(true);
        return t;
    });

    static Object field(Class<?> type, String name) throws Exception {
        Field value = type.getDeclaredField(name);
        value.setAccessible(true);
        return value.get(null);
    }

    @SuppressWarnings("unchecked")
    public static void init() {
        try (var config = new BufferedReader(new InputStreamReader(
                Wardrobe.class.getResourceAsStream("/local.txt"), StandardCharsets.UTF_8))) {
            root = Path.of(config.readLine());
            String id = config.readLine();
            Class<?> fabric = Class.forName("net.fabricmc.loader.api.FabricLoader");
            Object api = fabric.getMethod("getInstance").invoke(null);
            Path game = (Path) fabric.getMethod("getGameDir").invoke(api);
            if (!Files.isSameFile(game, Path.of(config.readLine()))) return;
            live = root.resolve(id + ".live");
            seen = root.resolve(id + ".seen");
            String avatar = "org.figuramc.figura.avatar.";
            Class<?> manager = Class.forName(avatar + "AvatarManager");
            Class<?> data = Class.forName(avatar + "UserData");
            users = (Map<UUID, Object>) field(manager, "LOADED_USERS");
            fetched = (Set<UUID>) field(manager, "FETCHED_USERS");
            user = data.getConstructor(UUID.class);
            clear = data.getMethod("clear");
            mainAvatar = data.getMethod("getMainAvatar");
            // Use only the parsing stage. Avoid changing the owner's watch keys.
            Class<?> local = Class.forName(avatar + "local.LocalAvatarLoader");
            parse = Arrays.stream(local.getDeclaredMethods()).filter(m ->
                Modifier.isStatic(m.getModifiers()) && m.isSynthetic() &&
                Arrays.equals(m.getParameterTypes(), new Class<?>[]{data, Path.class})
            ).findFirst().orElseThrow();
            parse.setAccessible(true);
            String ticks = "net.fabricmc.fabric.api.client.event.lifecycle.v1.ClientTickEvents";
            Class<?> listener = Class.forName(ticks + "$EndTick");
            Object event = Class.forName(ticks).getField("END_CLIENT_TICK").get(null);
            Object handler = Proxy.newProxyInstance(listener.getClassLoader(), new Class<?>[]{listener},
                (p, method, args) -> switch (method.getName()) {
                    case "hashCode" -> System.identityHashCode(p);
                    case "equals" -> p == args[0];
                    case "toString" -> "Presence wardrobe";
                    default -> { tick(args[0]); yield null; }
                });
            Class.forName("net.fabricmc.fabric.api.event.Event")
                .getMethod("register", Object.class).invoke(event, handler);
        } catch (Exception | LinkageError e) {
            System.err.println("[Presence] Wardrobe unavailable: " + e);
        }
    }

    private static final class Slot {
        final String outfit;
        final Object data;
        final CompletableFuture<Void> ready;
        Object previous;
        boolean previouslyFetched, applied;

        Slot(UUID id, String outfit) throws Exception {
            this.outfit = outfit;
            data = user.newInstance(id);
            ready = CompletableFuture.runAsync(() -> {
                try {
                    Path path = root.resolve("avatars").resolve(outfit);
                    if (!path.toRealPath().getParent().equals(root.resolve("avatars").toRealPath()))
                        throw new IOException("Invalid outfit");
                    parse.invoke(null, data, path);
                } catch (Exception e) {
                    throw new CompletionException(e);
                }
            }, loader);
        }

        String apply(UUID id) throws Exception {
            if (!ready.isDone()) return "loading";
            if (ready.isCompletedExceptionally()) return "load_failed";
            Object avatar = mainAvatar.invoke(data);
            if (avatar == null) return "load_failed";
            if (!avatar.getClass().getField("loaded").getBoolean(avatar)) return "loading";
            if (avatar.getClass().getField("renderer").get(avatar) == null ||
                    avatar.getClass().getField("scriptError").getBoolean(avatar)) return "load_failed";
            if (!applied) {
                previous = users.put(id, data);
                previouslyFetched = !fetched.add(id);
                applied = true;
            }
            return users.get(id) == data ? "loaded" : "load_failed";
        }

        void restore(UUID id) throws Exception {
            if (applied && users.get(id) == data) {
                if (previous == null) users.remove(id);
                else users.put(id, previous);
                if (!previouslyFetched) fetched.remove(id);
            }
            if (ready.isDone()) clear.invoke(data);
            else ready.whenComplete((unused, error) -> {
                try { clear.invoke(data); } catch (Exception ignored) {}
            });
        }
    }

    static void release() throws Exception {
        label = null;
        for (UUID id : List.copyOf(slots.keySet())) slots.remove(id).restore(id);
    }

    static String apply(UUID id, String outfit) throws Exception {
        Slot old = slots.get(id);
        if (old != null && !outfit.equals(old.outfit)) slots.remove(id).restore(id);
        if (outfit.equals("-")) return "loaded";
        if (!slots.containsKey(id)) slots.put(id, new Slot(id, outfit));
        String status = slots.get(id).apply(id);
        if ("load_failed".equals(status) && slots.get(id).applied) slots.remove(id).restore(id);
        return status;
    }

    static UUID uuid(Object player) throws Exception {
        return (UUID) player.getClass().getMethod("method_5667").invoke(player);
    }

    static String update(Object client, String[] lines) throws Exception {
        UUID owner = UUID.fromString(lines[0]), bot = UUID.fromString(lines[1]);
        Object local = client.getClass().getField("field_1724").get(client);
        Object world = client.getClass().getField("field_1687").get(client);
        boolean present = false;
        if (world != null && local != null && owner.equals(uuid(local)) && !owner.equals(bot)) {
            for (Object player : (List<?>) world.getClass().getMethod("method_18456").invoke(world))
                if (bot.equals(uuid(player))) { present = true; break; }
        }
        if (!present) {
            release();
            return "waiting_for_players";
        }
        label = new Label(bot, lines.length == 6 ? lines[5] : "");
        for (UUID id : List.copyOf(slots.keySet()))
            if (!id.equals(owner) && !id.equals(bot)) slots.remove(id).restore(id);
        String first = apply(owner, lines[2]), second = apply(bot, lines[3]);
        return first.equals("loaded") ? second : first;
    }

    static void tick(Object client) {
        long now = System.currentTimeMillis();
        if (now < next) return;
        next = now + 1000;
        String digest = "-", status = "waiting_for_players";
        try {
            if (Files.isRegularFile(live) && Math.abs(now - Files.getLastModifiedTime(live).toMillis()) < 12000
                    && Files.size(live) < 512) {
                String lease = Files.readString(live).replace("\r\n", "\n");
                String[] lines = lease.split("\n");
                if ((lines.length != 5 && lines.length != 6) ||
                        (lines.length == 6 && !lines[5].matches("(?U)[\\w ·-]{1,32}")) ||
                        !lines[2].matches("-|[a-f0-9]{64}") ||
                        !lines[3].matches("-|[a-f0-9]{64}")) throw new IOException("Invalid outfit");
                digest = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                        .digest(lease.getBytes(StandardCharsets.UTF_8)));
                status = update(client, lines);
            } else release();
        } catch (Exception | LinkageError e) {
            status = "load_failed";
            try { release(); } catch (Exception ignored) {}
        }
        try {
            Files.writeString(seen, digest + "\n" + status);
        } catch (IOException ignored) {}
    }
}
