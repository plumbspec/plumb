using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;

namespace PlumbSpec.Mutation
{
    /// <summary>
    /// A change to the instructions of one method, as the instrumenter makes it while the runtime compiles that method:
    /// which instruction (by the offset it had in the compiled code), what must be there, and what is put in its place,
    /// before it and after it.
    /// </summary>
    /// <remarks>
    /// An instruction is written <c>ordinal[:operand]</c>, the ordinal in hex as the engine numbers opcodes (a one-byte
    /// opcode as it is, a two-byte one as <c>0x100</c> plus its second byte) and the operand a letter for its kind and its
    /// value: <c>i</c> a 32-bit integer, <c>l</c> a 64-bit one, <c>f</c> and <c>d</c> a float and a double, <c>t</c> the
    /// target the instruction replaced jumped to. Everything a rule needs to know about C# was decided here, in the worker,
    /// so the instrumenter, which runs inside somebody else's process, only carries out a list.
    /// </remarks>
    internal sealed record Edit(int Offset, int Expect, string? Replace, IReadOnlyList<string> Before,
                                IReadOnlyList<string> After)
    {
        /// <summary>The line the instrumenter reads: module, method token, then the rest, an empty list as <c>-</c>.</summary>
        public string ToLine(IlSite site) => string.Join("\t", new[]
        {
            site.Module,
            site.Token.ToString("x", CultureInfo.InvariantCulture),
            Offset.ToString(CultureInfo.InvariantCulture),
            Edits.Ordinal(Expect).ToString("x", CultureInfo.InvariantCulture),
            Replace ?? "-",
            Before.Count == 0 ? "-" : string.Join(" ", Before),
            After.Count == 0 ? "-" : string.Join(" ", After),
        });
    }

    /// <summary>What an instruction the wire asks of a site comes to in the compiled code, or nothing where C# cannot say it.</summary>
    internal static class Edits
    {
        /// <summary>The wire's instructions this worker can render.</summary>
        public static readonly string[] Declared = { "replace_relation", "negate_condition", "negate_value", "next_value", "no_value" };

        private const int LdcI4_1 = 0x17, Pop = 0x26, Add = 0x58, Xor = 0x61, ConvI = 0xD3;

        // The way each relation is said by a comparison that leaves its answer on the stack: which one, and whether the
        // answer is negated after (C# has no instruction for !=, >= or <=).
        private static readonly Dictionary<string, (string Bare, bool Negated)> Said = new()
        {
            ["=="] = ("==", false), ["!="] = ("==", true), ["<"] = ("<", false), [">="] = ("<", true),
            [">"] = (">", false), ["<="] = (">", true),
        };

        public static Edit? Render(IlSite site, string instruction, string? to)
        {
            switch (instruction)
            {
                case "replace_relation" when to != null && site.Wire.Kind == "comparison":
                    return site.Shape == Shape.Compare ? Relate(site, to) : site.Shape == Shape.Fused ? Refuse(site, to) : null;
                case "negate_condition" when site.Wire.Kind == "branch":
                    return Negate(site);
                case "negate_value" when site.Wire.Returned == "boolean" && Returns(site):
                    return Put(site, Spec(LdcI4_1), Spec(Xor));
                case "next_value" when site.Wire.Returned == "numeric" && Returns(site):
                    return Put(site, Next(site.Numeric));
                case "no_value" when site.Wire.Returned == "other" && Returns(site):
                    return Put(site, Spec(Pop), Spec(IlSites.Ldnull));
                default:
                    return null;
            }
        }

        private static bool Returns(IlSite site) => site.Shape == Shape.Store || site.Shape == Shape.Ret;

        /// <summary>Before the instruction that takes the returned value: what turns it into another.</summary>
        private static Edit Put(IlSite site, params string[] before) => new(site.Offset, site.Op, null, before, Array.Empty<string>());

        private static string[] Next(string numeric) => numeric switch
        {
            "i8" => new[] { Spec(0x21, "l", "1"), Spec(Add) },
            "r4" => new[] { Spec(0x22, "f", "1"), Spec(Add) },
            "r8" => new[] { Spec(0x23, "d", "1"), Spec(Add) },
            "i" => new[] { Spec(LdcI4_1), Spec(ConvI), Spec(Add) },
            _ => new[] { Spec(LdcI4_1), Spec(Add) },
        };

        // ---- a comparison that leaves its answer ----------------------------------------------------------------------

        private static Edit? Relate(IlSite site, string to)
        {
            if (!Said.TryGetValue(to, out var say)) return null;
            var op = say.Bare switch
            {
                "==" => IlSites.Ceq,
                "<" => site.Unsigned ? IlSites.CltUn : IlSites.Clt,
                _ => site.Unsigned ? IlSites.CgtUn : IlSites.Cgt,
            };
            // The answer is negated where the target says so and where the compiler already negated it, and twice is not at
            // all: a negation is added only where the two disagree.
            var add = say.Negated != site.Negated;
            var after = add ? new[] { Spec(IlSites.Ldc0), Spec(IlSites.Ceq) } : Array.Empty<string>();
            return new Edit(site.Offset, site.Op, op == site.Op ? null : Spec(op), Array.Empty<string>(), after);
        }

        // ---- a jump --------------------------------------------------------------------------------------------------

        /// <summary>A fused jump says its comparison and its jump at once, and a relation is asked of the comparison: the
        /// jump taken is the relation as written where the jump goes round again, and its negation where it skips.</summary>
        private static Edit? Refuse(IlSite site, string to)
        {
            if (!Said.ContainsKey(to) || !IlSites.IsFused(site.Op, out _, out var isShort, out _)) return null;
            return Jump(site, Taken(site.Inverted ? IlSites.Negation(to) : to, site.Unsigned, isShort));
        }

        private static Edit? Negate(IlSite site)
        {
            switch (site.Shape)
            {
                case Shape.Truth:
                    var flipped = site.Op switch
                    {
                        IlSites.BrfalseS => IlSites.BrtrueS, IlSites.BrtrueS => IlSites.BrfalseS,
                        IlSites.Brfalse => IlSites.Brtrue, _ => IlSites.Brfalse,
                    };
                    return Jump(site, flipped);
                case Shape.Fused:
                    if (!IlSites.IsFused(site.Op, out var taken, out var isShort, out _)) return null;
                    return Jump(site, Taken(IlSites.Negation(taken), site.Unsigned, isShort));
                default:
                    return null;
            }
        }

        private static Edit Jump(IlSite site, int op) =>
            new(site.Offset, site.Op, Spec(op, "t", ""), Array.Empty<string>(), Array.Empty<string>());

        /// <summary>The fused jump that is taken when <paramref name="relation"/> holds.</summary>
        private static int Taken(string relation, bool unsigned, bool isShort)
        {
            var at = relation switch
            {
                "==" => 0, "!=" => 5, ">=" => unsigned ? 6 : 1, ">" => unsigned ? 7 : 2, "<=" => unsigned ? 8 : 3, _ => unsigned ? 9 : 4,
            };
            return isShort ? new[] { 0x2E, 0x2F, 0x30, 0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37 }[at] : 0x3B + at;
        }

        // ---- writing an instruction ----------------------------------------------------------------------------------

        internal static int Ordinal(int op) => op >= 0xFE00 ? 0x100 | (op & 0xFF) : op;

        private static string Spec(int op) => Ordinal(op).ToString("x", CultureInfo.InvariantCulture);

        private static string Spec(int op, string kind, string value) => Spec(op) + ":" + kind + value;
    }
}
