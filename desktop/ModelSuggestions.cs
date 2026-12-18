using System.Globalization;
using System.Net;
using System.Text.RegularExpressions;

namespace LocalAI;

internal sealed record ModelChoice(string Name, decimal? Billions, bool Tools = false)
{
    public bool Matches(decimal minimum) => minimum == 0 || Billions >= minimum;
}

internal static partial class ModelSuggestions
{
    public const string LibraryUrl = "https://ollama.com/library?sort=popular";
    public static readonly ModelChoice[] Offline =
    [
        new("qwen3.5:4b", 4, true), new("qwen3.5:9b", 9, true), new("qwen3.5:27b", 27, true),
        new("qwen2.5-coder:7b", 7, true), new("qwen2.5-coder:14b", 14, true), new("qwen2.5-coder:32b", 32, true),
        new("gpt-oss:20b", 20, true), new("gpt-oss:120b", 120, true)
    ];
    private static readonly HttpClient Client = new(new HttpClientHandler
    {
        AutomaticDecompression = DecompressionMethods.All
    })
    {
        Timeout = TimeSpan.FromSeconds(15),
        MaxResponseContentBufferSize = 4 * 1024 * 1024
    };

    [GeneratedRegex("""<a\s+href="/(?:library/)?([a-z0-9][a-z0-9._-]*(?:/[a-z0-9][a-z0-9._-]*)?)"\s+class="group\s+(?:w-full|grid)\b[^"]*"[^>]*>(.*?)</a>""",
        RegexOptions.Singleline | RegexOptions.IgnoreCase)]
    private static partial Regex Cards();

    // Model variants have a blue size pill. The plain number followed by M is a download count.
    [GeneratedRegex("""<span\b[^>]*class="[^"]*\btext-blue-600\b[^"]*"[^>]*>\s*(\d+(?:\.\d+)?[mb](?:-a\d+(?:\.\d+)?[mb])?)\s*</span>""",
        RegexOptions.IgnoreCase)]
    private static partial Regex Sizes();

    [GeneratedRegex(@">\s*tools\s*</span>", RegexOptions.IgnoreCase)]
    private static partial Regex Tools();

    [GeneratedRegex(@"^(\d+(?:\.\d+)?)\s*([kmbt])$", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex ParameterSize();

    [GeneratedRegex(@"^(\d+(?:\.\d+)?[mb])(?:-|$)", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex SizeTag();

    public static async Task<ModelChoice[]> SearchAsync(string query, CancellationToken cancellation)
    {
        var terms = query.Split(':', 2);
        var url = terms[0].Length == 0 ? LibraryUrl : "https://ollama.com/search?q=" + Uri.EscapeDataString(terms[0]);
        return Filter(Parse(await Client.GetStringAsync(url, cancellation)), query).ToArray();
    }

    internal static IEnumerable<ModelChoice> Filter(IEnumerable<ModelChoice> choices, string query) =>
        choices.Where(model => model.Name.Contains(query, StringComparison.OrdinalIgnoreCase));

    internal static ModelChoice[] SortChoices(IEnumerable<ModelChoice> installed, IEnumerable<ModelChoice> found, decimal minimum) =>
        installed.Concat(found).DistinctBy(model => model.Name, StringComparer.OrdinalIgnoreCase)
            .Where(model => model.Matches(minimum))
            .OrderBy(model => model.Billions is null).ThenBy(model => model.Billions)
            .ThenBy(model => model.Name, StringComparer.OrdinalIgnoreCase).ToArray();

    internal static ModelChoice[] Parse(string html)
    {
        return Cards().Matches(html).SelectMany(card =>
        {
            var body = card.Groups[2].Value;
            var tools = Tools().IsMatch(body);
            var sizes = Sizes().Matches(body);
            if (sizes.Count == 0) return new[] { new ModelChoice(card.Groups[1].Value + ":latest", null, tools) };
            return sizes.Select(size =>
            {
                var name = $"{card.Groups[1].Value}:{size.Groups[1].Value.ToLowerInvariant()}";
                return new ModelChoice(name, ReadBillions(name, null), tools);
            });
        }).DistinctBy(model => model.Name, StringComparer.OrdinalIgnoreCase).ToArray();
    }

    internal static ModelChoice[] Recommend(IEnumerable<ModelChoice> catalog, decimal minimum)
    {
        var eligible = catalog.Where(model => model.Tools && (minimum == 0
            ? model.Billions is >= 2 and <= 12
            : model.Matches(minimum)));
        return eligible.GroupBy(model => model.Name[..model.Name.LastIndexOf(':')], StringComparer.OrdinalIgnoreCase)
            .Select(family => minimum == 0
                ? family.MaxBy(model => model.Billions)!
                : family.MinBy(model => model.Billions)!)
            .Take(3).ToArray();
    }

    internal static decimal? ReadBillions(string name, string? metadata)
    {
        var size = ParameterSize().Match(metadata?.Trim() ?? "");
        if (!size.Success)
        {
            var tag = name.LastIndexOf(':');
            if (tag < 0) return null;
            size = ParameterSize().Match(SizeTag().Match(name[(tag + 1)..]).Groups[1].Value);
        }
        if (!size.Success || !decimal.TryParse(size.Groups[1].Value, NumberStyles.AllowDecimalPoint,
            CultureInfo.InvariantCulture, out var amount) || amount <= 0 || amount > 1_000_000)
            return null;

        return char.ToLowerInvariant(size.Groups[2].Value[0]) switch
        {
            'k' => amount / 1_000_000,
            'm' => amount / 1_000,
            't' => amount * 1_000,
            _ => amount
        };
    }
}
