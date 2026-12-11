using Markdig;
using Markdig.Syntax;
using Markdig.Syntax.Inlines;

namespace LocalAI.UI;

// Render the Markdown syntax tree as native text. It never invokes a browser,
// fetches images or links, or interprets model output as HTML or RTF.
internal sealed class MarkdownTranscript(Font body, Font code) : IDisposable
{
    private static readonly MarkdownPipeline Parser = new MarkdownPipelineBuilder().DisableHtml().Build();
    private readonly Font heading = new(body.FontFamily, body.Size + 2, FontStyle.Bold);
    private readonly Font bold = new(body, FontStyle.Bold);
    private readonly Font italic = new(body, FontStyle.Italic);

    public void Append(RichTextBox target, string source) => Blocks(target, Markdown.Parse(source, Parser));

    private void Blocks(RichTextBox target, ContainerBlock blocks)
    {
        foreach (var block in blocks)
        {
            switch (block)
            {
                case CodeBlock formatted:
                    Write(target, formatted.Lines.ToString() + "\n\n", code);
                    break;
                case ListBlock list:
                    var index = int.TryParse(list.OrderedStart, out var start) ? start : 1;
                    foreach (var entry in list.OfType<ListItemBlock>())
                    {
                        Write(target, list.IsOrdered ? $"{index++}. " : "• ", body);
                        Blocks(target, entry);
                    }
                    break;
                case QuoteBlock quote:
                    Write(target, "│ ", body);
                    Blocks(target, quote);
                    break;
                case ThematicBreakBlock:
                    Write(target, "────────────────\n\n", body);
                    break;
                case LeafBlock { Inline: { } inline }:
                    Inlines(target, inline, block is HeadingBlock ? heading : body);
                    Write(target, "\n\n", body);
                    break;
                case ContainerBlock children:
                    Blocks(target, children);
                    break;
            }
        }
    }

    private void Inlines(RichTextBox target, ContainerInline container, Font font)
    {
        foreach (var item in container)
        {
            switch (item)
            {
                case LiteralInline literal:
                    Write(target, literal.Content.ToString(), font);
                    break;
                case CodeInline span:
                    Write(target, span.Content, code);
                    break;
                case LineBreakInline:
                    Write(target, "\n", font);
                    break;
                case AutolinkInline link:
                    Write(target, link.Url, font);
                    break;
                case HtmlEntityInline entity:
                    Write(target, entity.Transcoded.ToString(), font);
                    break;
                case EmphasisInline emphasis:
                    Inlines(target, emphasis, emphasis.DelimiterCount == 2 ? bold : italic);
                    break;
                case ContainerInline children:
                    Inlines(target, children, font);
                    break;
            }
        }
    }

    private static void Write(RichTextBox target, string text, Font font)
    {
        target.SelectionFont = font;
        target.AppendText(text);
    }

    public void Dispose()
    {
        heading.Dispose();
        bold.Dispose();
        italic.Dispose();
    }
}
