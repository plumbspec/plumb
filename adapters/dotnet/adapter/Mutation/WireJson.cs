using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Text;
using System.Text.Json;

namespace PlumbSpec.Mutation
{
    /// <summary>
    /// The wire's JSON, as plain values: an object is a <see cref="Dictionary{TKey, TValue}"/> kept in the order it was
    /// read, an array a <see cref="List{T}"/>, a number a <see cref="long"/> (the wire has no other), and the rest
    /// strings, booleans and null. Nothing here knows what a request means.
    /// </summary>
    internal static class WireJson
    {
        /// <summary>A line that is not JSON, or is JSON the wire has no word for (a number that is not an integer).</summary>
        internal sealed class Malformed : Exception
        {
            public Malformed(string why) : base(why) { }
        }

        public static object? Parse(string text)
        {
            try
            {
                using var document = JsonDocument.Parse(text, new JsonDocumentOptions { MaxDepth = 64 });
                return Read(document.RootElement);
            }
            catch (JsonException bad)
            {
                throw new Malformed(bad.Message);
            }
        }

        private static object? Read(JsonElement element)
        {
            switch (element.ValueKind)
            {
                case JsonValueKind.Object:
                    var map = new Dictionary<string, object?>(StringComparer.Ordinal);
                    foreach (var property in element.EnumerateObject()) map[property.Name] = Read(property.Value);
                    return map;
                case JsonValueKind.Array:
                    var list = new List<object?>();
                    foreach (var item in element.EnumerateArray()) list.Add(Read(item));
                    return list;
                case JsonValueKind.String: return element.GetString();
                case JsonValueKind.True: return true;
                case JsonValueKind.False: return false;
                case JsonValueKind.Null: return null;
                case JsonValueKind.Number:
                    if (element.TryGetInt64(out var whole)) return whole;
                    throw new Malformed("a number on the wire is an integer");
                default: throw new Malformed("not JSON");
            }
        }

        /// <summary>One line, with the characters a line reader would split on written as escapes.</summary>
        public static string Write(object? value)
        {
            var o = new StringBuilder();
            Write(o, value);
            return o.ToString();
        }

        private static void Write(StringBuilder o, object? value)
        {
            switch (value)
            {
                case null: o.Append("null"); break;
                case string s: Quote(o, s); break;
                case bool b: o.Append(b ? "true" : "false"); break;
                case int i: o.Append(i.ToString(CultureInfo.InvariantCulture)); break;
                case long l: o.Append(l.ToString(CultureInfo.InvariantCulture)); break;
                case IDictionary map:
                    o.Append('{');
                    var first = true;
                    foreach (DictionaryEntry entry in map)
                    {
                        if (!first) o.Append(',');
                        first = false;
                        Quote(o, (string)entry.Key);
                        o.Append(':');
                        Write(o, entry.Value);
                    }
                    o.Append('}');
                    break;
                case IEnumerable sequence:
                    o.Append('[');
                    var firstItem = true;
                    foreach (var item in sequence)
                    {
                        if (!firstItem) o.Append(',');
                        firstItem = false;
                        Write(o, item);
                    }
                    o.Append(']');
                    break;
                default: throw new InvalidOperationException("no JSON for " + value.GetType().Name);
            }
        }

        private static void Quote(StringBuilder o, string s)
        {
            o.Append('"');
            foreach (var c in s)
            {
                switch (c)
                {
                    case '"': o.Append("\\\""); break;
                    case '\\': o.Append("\\\\"); break;
                    case '\n': o.Append("\\n"); break;
                    case '\r': o.Append("\\r"); break;
                    case '\t': o.Append("\\t"); break;
                    default:
                        if (c < 0x20 || c == '\u2028' || c == '\u2029') o.Append("\\u").Append(((int)c).ToString("x4"));
                        else o.Append(c);
                        break;
                }
            }
            o.Append('"');
        }
    }
}
