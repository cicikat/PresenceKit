package presence;

import java.nio.file.*;
import java.nio.file.attribute.FileTime;
import java.util.*;

/** Offline lifecycle test. Simulates the Figura parsing boundary, not rendering. */
public final class WardrobeTest {
    public record Player(UUID id) {
        public UUID method_5667() { return id; }
    }

    public static class Data {
        public boolean loaded, scriptError;
        public Object renderer;
        public Data(UUID id) {}
        public void clear() { renderer = null; }
        public Object getMainAvatar() { return this; }
    }

    public static void parse(Data data, Path path) {
        data.renderer = path.getFileName().toString();
        data.loaded = true;
    }

    public Player field_1724;
    public WardrobeTest field_1687 = this;
    public List<Player> method_18456() { return players; }
    private final List<Player> players = new ArrayList<>();

    static void inject(String name, Object value) throws Exception {
        var field = Wardrobe.class.getDeclaredField(name);
        field.setAccessible(true);
        field.set(null, value);
    }

    void until(Path seen, String status) throws Exception {
        for (int i = 0; i < 100; i++) {
            inject("next", 0L);
            Wardrobe.tick(this);
            if (Files.readString(seen).endsWith("\n" + status)) return;
            Thread.sleep(10);
        }
        throw new AssertionError(Files.readString(seen));
    }

    public static void main(String[] args) throws Exception {
        Path root = Files.createTempDirectory("wardrobe-test");
        Path live = root.resolve("live"), seen = root.resolve("seen");
        String a = "a".repeat(64), b = "b".repeat(64), c = "c".repeat(64);
        for (String key : List.of(a, b, c)) Files.createDirectories(root.resolve("avatars").resolve(key));
        var client = new WardrobeTest();
        var owner = new Player(UUID.randomUUID());
        var bot = new Player(UUID.randomUUID());
        client.players.addAll(List.of(owner, bot));
        client.field_1724 = owner;
        Map<UUID, Data> users = new HashMap<>();
        Data original = new Data(owner.id);
        users.put(owner.id, original);
        inject("users", users);
        inject("fetched", new HashSet<UUID>());
        inject("root", root);
        inject("live", live);
        inject("seen", seen);
        inject("user", Data.class.getConstructor(UUID.class));
        inject("mainAvatar", Data.class.getMethod("getMainAvatar"));
        inject("clear", Data.class.getMethod("clear"));
        inject("parse", WardrobeTest.class.getMethod("parse", Data.class, Path.class));
        String prefix = owner.id + "\n" + bot.id + "\n" + a + "\n";
        Files.writeString(live, prefix + b + "\nsession\n同行者");
        client.until(seen, "loaded");
        if (!"同行者".equals(Wardrobe.displayName(bot.id)) || Wardrobe.displayName(owner.id) != null)
            throw new AssertionError("display name must bind to the companion only");
        if (!a.equals(users.get(owner.id).renderer) || !b.equals(users.get(bot.id).renderer))
            throw new AssertionError("swapped avatars");
        var first = users.get(owner.id);
        Files.writeString(live, prefix + c + "\nsession");
        client.until(seen, "loaded");
        if (users.get(owner.id) != first || !c.equals(users.get(bot.id).renderer))
            throw new AssertionError("outfit change affected owner");
        client.field_1724 = bot;
        client.until(seen, "waiting_for_players");
        if (Wardrobe.displayName(bot.id) != null) throw new AssertionError("stale name after player change");
        if (users.get(owner.id) != original || users.containsKey(bot.id))
            throw new AssertionError("identity mismatch did not restore original");
        client.field_1724 = owner;
        client.until(seen, "loaded");
        Files.setLastModifiedTime(live, FileTime.fromMillis(0));
        client.until(seen, "waiting_for_players");
        if (Wardrobe.displayName(bot.id) != null) throw new AssertionError("stale name after expiry");
        if (users.get(owner.id) != original || users.containsKey(bot.id))
            throw new AssertionError("expired lease did not restore original");
        System.out.println("PASS client identity, outfit swap, restore and expiry");
    }
}
