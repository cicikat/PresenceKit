using System;
using System.Collections.Generic;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using System.Threading.Tasks;

namespace EmeraldPresence;

public sealed class Pairing
{
    public string Endpoint { get; set; } = "";
    public string Token { get; set; } = "";
}

public sealed class Companion : IDisposable
{
    readonly HttpClient http;
    readonly string session = Guid.NewGuid().ToString("N");
    const string Contract = "presencekit-external-companion-v1";

    public Companion(Pairing config)
    {
        var url = new Uri(config.Endpoint);
        if (!(url.Scheme == "https" || (url.Scheme == "http" && url.IsLoopback))
            || url.UserInfo != "" || url.PathAndQuery != "/" || url.Fragment != ""
            || string.IsNullOrWhiteSpace(config.Token))
            throw new ArgumentException();
        http = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false, UseProxy = false })
        {
            BaseAddress = url, Timeout = TimeSpan.FromSeconds(60), MaxResponseContentBufferSize = 65536
        };
        http.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", config.Token);
    }

    public async Task<string> Send(string text, bool phone)
    {
        var data = new Dictionary<string, object> {
            ["contract"] = Contract, ["source"] = "stardew-companion",
            ["kind"] = phone ? "phone_message" : "opportunity",
            ["session_id"] = session, ["event_id"] = Guid.NewGuid().ToString("N"),
            ["created_at"] = DateTime.UtcNow.ToString("O"), ["activity_kind"] = "cozy_game",
            ["salience"] = "normal", ["retention_policy"] = "ephemeral", ["user_authored"] = phone,
            ["provenance"] = new { origin = phone ? "companion_phone_input" : "external_companion",
                                    authority = "stardew-companion", user_authored = phone },
            [phone ? "content" : "summary"] = text
        };
        using var body = new StringContent(JsonSerializer.Serialize(data), Encoding.UTF8, "application/json");
        using var response = await http.PostAsync("/integrations/companion/events", body).ConfigureAwait(false);
        response.EnsureSuccessStatusCode();
        using var doc = JsonDocument.Parse(await response.Content.ReadAsStringAsync().ConfigureAwait(false));
        var root = doc.RootElement;
        if (root.GetProperty("contract").GetString() != Contract) throw new FormatException();
        if (root.TryGetProperty("reply", out var reply) && reply.ValueKind == JsonValueKind.Object)
            return reply.GetProperty("content").GetString();
        return phone ? "本次没有回复。" : "";
    }

    public void Dispose() => http.Dispose();
}
