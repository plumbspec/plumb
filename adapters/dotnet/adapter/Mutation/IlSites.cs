using System;
using System.Collections.Generic;
using System.Collections.Immutable;
using System.IO;
using System.Linq;
using System.Reflection.Metadata;
using System.Reflection.Metadata.Ecma335;
using System.Reflection.PortableExecutable;

namespace PlumbSpec.Mutation
{
    /// <summary>How a site sits in the IL, which decides what an instruction asked of it becomes.</summary>
    internal enum Shape
    {
        /// <summary>A comparison that leaves its answer on the stack: <c>ceq</c>, <c>cgt</c>, <c>clt</c>.</summary>
        Compare,
        /// <summary>A comparison and the jump it decides, in one instruction: <c>ble</c>, <c>bne.un</c>.</summary>
        Fused,
        /// <summary>A jump on a truth value: <c>brtrue</c>, <c>brfalse</c>.</summary>
        Truth,
        /// <summary>A returned value stored in the local every <c>return</c> jumps to the end with.</summary>
        Store,
        /// <summary>A returned value, on the stack at a <c>ret</c>.</summary>
        Ret,
    }

    /// <summary>A site, and where it is in the compiled code: all the instrumenter needs to change it.</summary>
    internal sealed record IlSite(WireSite Wire, string Module, int Token, int Offset, int Op, Shape Shape,
                                  bool Negated, bool Inverted, bool Unsigned, string Numeric);

    /// <summary>
    /// The sites of compiled C#: where a comparison, a branch or a return is, read from the IL and tied to the source by the
    /// debug information the compiler wrote beside it.
    /// </summary>
    /// <remarks>
    /// <para>Mutation here is done on the compiled code, as the runtime compiles it, and never on the source: nothing is
    /// written, nothing is built, and a mutant is a few instructions swapped in a method that is about to run. So a site is
    /// a shape the C# compiler is known to emit. A comparison is one of the three ways it leaves a truth value
    /// (<c>ceq</c>, <c>cgt</c>, <c>clt</c>, with the instruction that negates one after it where the source said
    /// <c>!=</c>, <c>&gt;=</c> or <c>&lt;=</c>) or is fused into the jump it decides (a release build). A branch is a
    /// jump on a truth value. A return is a value stored for the single <c>ret</c> a debug build ends a method with, or put
    /// on the stack at each <c>ret</c> of a release build.</para>
    /// <para>A fused jump jumps when the source's condition is <i>false</i> where it skips a block (<c>if</c>, a
    /// conditional expression, <c>&amp;&amp;</c>) and when it is <i>true</i> where it goes round again (a loop's test): the
    /// direction of the jump tells which. The one shape that reads the other way round is the first operand of <c>||</c>,
    /// and there the relation named is the negation of the one written. A mutation asks for the negation and never for a
    /// neighbour, and negation commutes with that, so the mutant is still the one asked for; only the name differs.</para>
    /// <para>Code the compiler wrote and nobody did is left alone. A method is seen only where the debug information gives
    /// the instruction a line, and in the types the compiler made (an <c>async</c> method's state machine, a closure) only
    /// where that line is the instruction's own and not a hidden point: the plumbing of a state machine is hidden, and
    /// negating it would stop the program rather than test it.</para>
    /// </remarks>
    internal static class IlSites
    {
        // IL values: a one-byte opcode as it is, a two-byte opcode as 0xFE00 | its second byte.
        internal const int Ldnull = 0x14, Ldc0 = 0x16, Ret = 0x2A, BrS = 0x2B, Br = 0x38, BrfalseS = 0x2C, BrtrueS = 0x2D,
            Brfalse = 0x39, Brtrue = 0x3A, LeaveS = 0xDE, Leave = 0xDD, Switch = 0x45, Call = 0x28, Callvirt = 0x6F,
            Ceq = 0xFE01, Cgt = 0xFE02, CgtUn = 0xFE03, Clt = 0xFE04, CltUn = 0xFE05;

        // beq bge bgt ble blt bne.un bge.un bgt.un ble.un blt.un, short then long.
        private static readonly int[] FusedShort = { 0x2E, 0x2F, 0x30, 0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37 };
        private static readonly string[] FusedTaken = { "==", ">=", ">", "<=", "<", "!=", ">=", ">", "<=", "<" };

        public static bool IsFused(int op, out string taken, out bool isShort, out bool unsigned)
        {
            var at = Array.IndexOf(FusedShort, op);
            isShort = at >= 0;
            if (at < 0 && op >= 0x3B && op <= 0x44) at = op - 0x3B;
            taken = at < 0 ? "" : FusedTaken[at];
            unsigned = at >= 6;
            return at >= 0;
        }

        public static bool IsCompare(int op) => op == Ceq || op == Cgt || op == CgtUn || op == Clt || op == CltUn;

        public static string Negation(string relation) => relation switch
        {
            "==" => "!=", "!=" => "==", "<" => ">=", ">=" => "<", ">" => "<=", "<=" => ">", _ => relation,
        };

        /// <summary>Every site of the given modules that lies in a file under <paramref name="root"/>, in the order a person
        /// reading the code would meet them, each numbered by its file.</summary>
        public static List<IlSite> Find(string root, IEnumerable<string> modules)
        {
            var found = new List<IlSite>();
            var next = new Dictionary<string, int>(StringComparer.Ordinal);
            foreach (var module in modules.OrderBy(m => m, StringComparer.Ordinal))
                foreach (var site in Read(root, module))
                {
                    next.TryGetValue(site.Wire.File, out var position);
                    next[site.Wire.File] = position + 1;
                    found.Add(site with { Wire = site.Wire with { Position = position } });
                }
            return found;
        }

        private static IEnumerable<IlSite> Read(string root, string path)
        {
            var found = new List<IlSite>();
            using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
            using var pe = new PEReader(stream);
            if (!pe.HasMetadata) return found;
            MetadataReaderProvider? provider;
            if (!pe.TryOpenAssociatedPortablePdb(path, p => File.Exists(p) ? File.OpenRead(p) : null, out provider, out _) ||
                provider == null)
                return found;
            using (provider)
            {
                var md = pe.GetMetadataReader();
                var pdb = provider.GetMetadataReader();
                var file = Path.GetFileName(path);
                var documents = new Dictionary<DocumentHandle, string?>();
                foreach (var (type, handle, def, _) in Planning.Methods(md))
                {
                    var points = Points(pdb, handle);
                    if (points.Count == 0) continue;
                    byte[] code;
                    List<Il.Instruction> instructions;
                    try
                    {
                        code = pe.GetMethodBody(def.RelativeVirtualAddress).GetILBytes() ?? Array.Empty<byte>();
                        instructions = Il.Decode(code);
                    }
                    catch (Il.Unweavable)
                    {
                        continue;
                    }
                    var returned = Returned(md, def);
                    var generated = md.GetString(md.GetTypeDefinition(type).Name).StartsWith("<", StringComparison.Ordinal);
                    // An async method's value does not leave by `ret`: the state machine's `MoveNext` is void, and what the person
                    // returned goes to the builder's `SetResult` from the local every `return` stored it in.
                    var said = new Result("skip", "");
                    int asyncLocal = -1, asyncLoad = -1;
                    var isAsync = generated && md.GetString(def.Name) == "MoveNext" &&
                                  AsyncReturn(md, instructions, out said, out asyncLocal, out asyncLoad);
                    if (isAsync) returned = said;
                    var member = Members.Of(md, type, def);
                    var token = MetadataTokens.GetToken(handle);

                    IlSite? Make(Il.Instruction at, string kind, Shape shape, string? relation = null, string? returns = null,
                                 bool negated = false, bool inverted = false, bool unsigned = false, string numeric = "")
                    {
                        var governing = Governing(points, at.Offset, generated);
                        if (governing == null) return null;
                        var (line, document) = governing.Value;
                        if (!documents.TryGetValue(document, out var relative))
                            documents[document] = relative = Relative(root, pdb.GetString(pdb.GetDocument(document).Name));
                        if (relative == null) return null;
                        return new IlSite(new WireSite(kind, member, relative, line, 0, relation, returns, false), file, token,
                                          at.Offset, at.Op, shape, negated, inverted, unsigned, numeric);
                    }

                    var byOffset = instructions.ToDictionary(i => i.Offset);
                    var ends = EndOfMethod(instructions, out var retLocal, out var endOffset);
                    var trailing = new HashSet<int>();
                    for (var k = 0; k < instructions.Count; k++)
                    {
                        var at = instructions[k];
                        var previous = k > 0 ? instructions[k - 1] : null;
                        if (IsCompare(at.Op) && !trailing.Contains(at.Offset))
                        {
                            var negated = k + 2 < instructions.Count && instructions[k + 1].Op == Ldc0 &&
                                          instructions[k + 2].Op == Ceq;
                            if (negated) trailing.Add(instructions[k + 2].Offset);
                            var relation = at.Op switch
                            {
                                Ceq => "==", Cgt or CgtUn => ">", _ => "<",
                            };
                            // `x != null` and a bool made into a number (`x > 0`, unsigned) are both "is not zero".
                            if (at.Op == CgtUn && (previous?.Op == Ldnull || previous?.Op == Ldc0)) relation = "!=";
                            if (negated) relation = Negation(relation);
                            Add(found, Make(at, "comparison", Shape.Compare, relation, null, negated, false,
                                            at.Op == CgtUn || at.Op == CltUn));
                        }
                        else if (IsFused(at.Op, out var taken, out var isShort, out var unsigned))
                        {
                            var inverted = Target(at, isShort) > at.Offset;
                            var relation = inverted ? Negation(taken) : taken;
                            Add(found, Make(at, "comparison", Shape.Fused, relation, null, false, inverted, unsigned));
                            Add(found, Make(at, "branch", Shape.Fused, null, null, false, inverted, unsigned));
                        }
                        else if (at.Op == BrfalseS || at.Op == BrtrueS || at.Op == Brfalse || at.Op == Brtrue)
                        {
                            Add(found, Make(at, "branch", Shape.Truth));
                        }
                        else if (returned.Kind != "void" && returned.Kind != "skip" && previous?.Op != Ldnull)
                        {
                            var isStore = isAsync
                                ? Stores(at, asyncLocal) && k + 1 < instructions.Count && LeavesBefore(instructions[k + 1], asyncLoad)
                                : retLocal >= 0 && Stores(at, retLocal) && k + 1 < instructions.Count &&
                                  GoesTo(instructions[k + 1], endOffset);
                            var isRet = !isAsync && at.Op == Ret && !(retLocal >= 0 && ends && k == instructions.Count - 1);
                            if (isStore || isRet)
                                Add(found, Make(at, "return", isStore ? Shape.Store : Shape.Ret, null, returned.Kind,
                                                numeric: returned.Numeric));
                        }
                    }
                }
            }
            return found;
        }

        private static void Add(List<IlSite> into, IlSite? site)
        {
            if (site != null) into.Add(site);
        }

        // ---- reading the debug information -----------------------------------------------------------------------------

        private readonly record struct Point(int Offset, int Line, bool Hidden, DocumentHandle Document);

        private static List<Point> Points(MetadataReader pdb, MethodDefinitionHandle handle)
        {
            var information = pdb.GetMethodDebugInformation(MetadataTokens.MethodDebugInformationHandle(
                MetadataTokens.GetRowNumber(handle)));
            return information.GetSequencePoints()
                .Select(p => new Point(p.Offset, p.IsHidden ? 0 : p.StartLine, p.IsHidden, p.Document))
                .OrderBy(p => p.Offset).ToList();
        }

        /// <summary>The line an instruction is on: the last point at or before it. In code the compiler made, a hidden point
        /// is no line at all; in code somebody wrote, the jump that follows a condition is hidden and belongs to the line
        /// before it.</summary>
        private static (int Line, DocumentHandle Document)? Governing(List<Point> points, int offset, bool generated)
        {
            var at = -1;
            for (var i = 0; i < points.Count && points[i].Offset <= offset; i++) at = i;
            while (at >= 0 && points[at].Hidden && !generated) at--;
            return at < 0 || points[at].Hidden ? null : (points[at].Line, points[at].Document);
        }

        /// <summary>A file the debug information names, as a path inside the project written with <c>/</c>, or null where it
        /// is not a file there.</summary>
        private static string? Relative(string root, string name)
        {
            try
            {
                var full = Path.GetFullPath(name.Replace('\\', '/'));
                var folder = root.TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
                if (!full.StartsWith(folder, StringComparison.Ordinal) || !File.Exists(full)) return null;
                return full.Substring(folder.Length).Replace(Path.DirectorySeparatorChar, '/');
            }
            catch (Exception bad) when (bad is ArgumentException or NotSupportedException or PathTooLongException)
            {
                return null;
            }
        }

        // ---- reading the IL ------------------------------------------------------------------------------------------

        private static int Target(Il.Instruction at, bool isShort) =>
            at.Offset + at.Size + (isShort ? (sbyte)at.Operand[0] : BitConverter.ToInt32(at.Operand, 0));

        private static bool GoesTo(Il.Instruction at, int offset)
        {
            if (at.Offset == offset) return true;
            return (at.Op == BrS || at.Op == LeaveS) ? Target(at, true) == offset
                 : (at.Op == Br || at.Op == Leave) && Target(at, false) == offset;
        }

        /// <summary>A method that ends <c>ldloc.N; ret</c> is one whose every <c>return</c> stores into local N and jumps to
        /// the end: a debug build's way of having one exit.</summary>
        private static bool EndOfMethod(List<Il.Instruction> instructions, out int local, out int offset)
        {
            local = -1;
            offset = -1;
            if (instructions.Count < 2 || instructions[^1].Op != Ret) return false;
            var load = instructions[^2];
            var n = Local(load, 0x06, 0x11, 0xFE0C);
            if (n < 0) return false;
            local = n;
            offset = load.Offset;
            return true;
        }

        private static bool Stores(Il.Instruction at, int local) => Local(at, 0x0A, 0x13, 0xFE0E) == local;

        /// <summary>A <c>leave</c> that goes forward to somewhere at or before <paramref name="offset"/>: out of the <c>try</c> an
        /// async method's body is in, towards the end where the result is handed to the builder.</summary>
        private static bool LeavesBefore(Il.Instruction at, int offset)
        {
            if (at.Op != Leave && at.Op != LeaveS) return false;
            var target = Target(at, at.Op == LeaveS);
            return target > at.Offset && target <= offset;
        }

        /// <summary>
        /// What an async method returns, read from its state machine: the value goes to <c>SetResult(value)</c> on the builder,
        /// loaded from one local, and the builder's type says what kind of value it is (<c>AsyncTaskMethodBuilder&lt;int&gt;</c>).
        /// A builder with no type argument carries no value, and there is nothing to change.
        /// </summary>
        private static bool AsyncReturn(MetadataReader md, List<Il.Instruction> instructions, out Result result, out int local,
                                        out int loadOffset)
        {
            result = new Result("skip", "");
            local = -1;
            loadOffset = -1;
            for (var k = 1; k < instructions.Count; k++)
            {
                var call = instructions[k];
                if (call.Op != Call && call.Op != Callvirt) continue;
                var loaded = Local(instructions[k - 1], 0x06, 0x11, 0xFE0C);
                if (loaded < 0) continue;
                var kind = SetResultOf(md, BitConverter.ToInt32(call.Operand, 0));
                if (kind == null) continue;
                result = kind.Value;
                local = loaded;
                loadOffset = instructions[k - 1].Offset;
                return true;
            }
            return false;
        }

        /// <summary>The kind of value a call to <c>SetResult</c> on a builder constructed over one type hands over, or nothing
        /// where the call is something else.</summary>
        private static Result? SetResultOf(MetadataReader md, int token)
        {
            var handle = MetadataTokens.EntityHandle(token);
            if (handle.Kind != HandleKind.MemberReference) return null;
            var member = md.GetMemberReference((MemberReferenceHandle)handle);
            if (md.GetString(member.Name) != "SetResult" || member.Parent.Kind != HandleKind.TypeSpecification) return null;
            try
            {
                return Classify(md.GetTypeSpecification((TypeSpecificationHandle)member.Parent)
                                  .DecodeSignature(new BuilderOf(Kinds.Instance), null));
            }
            catch (BadImageFormatException)
            {
                return null;
            }
        }

        /// <summary>The local a load or a store names, or -1: <paramref name="short0"/> is the first of the four one-byte forms.</summary>
        private static int Local(Il.Instruction at, int short0, int shortOp, int longOp)
        {
            if (at.Op >= short0 && at.Op < short0 + 4) return at.Op - short0;
            if (at.Op == shortOp) return at.Operand[0];
            if (at.Op == longOp) return BitConverter.ToUInt16(at.Operand, 0);
            return -1;
        }

        // ---- what a method returns -----------------------------------------------------------------------------------

        private readonly record struct Result(string Kind, string Numeric);

        private static Result Returned(MetadataReader md, MethodDefinition def)
        {
            string type;
            try
            {
                type = def.DecodeSignature(Kinds.Instance, null).ReturnType;
            }
            catch (BadImageFormatException)
            {
                return new Result("skip", "");
            }
            return Classify(type);
        }

        private static Result Classify(string type)
        {
            return type switch
            {
                "void" => new Result("void", ""),
                "bool" => new Result("boolean", ""),
                "ref" => new Result("other", ""),
                "i4" or "i8" or "r4" or "r8" or "i" => new Result("numeric", type),
                _ => new Result("skip", ""),
            };
        }

        /// <summary>The type a builder was constructed over, as <see cref="Kinds"/> says it: the one type argument of
        /// <c>AsyncTaskMethodBuilder&lt;T&gt;</c>. Every other type is read as it is, and the builder itself is not a value.</summary>
        private sealed class BuilderOf : ISignatureTypeProvider<string, object?>
        {
            private readonly Kinds kinds;

            public BuilderOf(Kinds kinds) => this.kinds = kinds;

            public string GetGenericInstantiation(string genericType, ImmutableArray<string> typeArguments) =>
                typeArguments.Length == 1 ? typeArguments[0] : "skip";

            public string GetPrimitiveType(PrimitiveTypeCode code) => kinds.GetPrimitiveType(code);
            public string GetTypeFromDefinition(MetadataReader reader, TypeDefinitionHandle handle, byte rawTypeKind) =>
                kinds.GetTypeFromDefinition(reader, handle, rawTypeKind);
            public string GetTypeFromReference(MetadataReader reader, TypeReferenceHandle handle, byte rawTypeKind) =>
                kinds.GetTypeFromReference(reader, handle, rawTypeKind);
            public string GetTypeFromSpecification(MetadataReader reader, object? context, TypeSpecificationHandle handle,
                                                    byte rawTypeKind) =>
                reader.GetTypeSpecification(handle).DecodeSignature(this, context);
            public string GetSZArrayType(string elementType) => kinds.GetSZArrayType(elementType);
            public string GetArrayType(string elementType, ArrayShape shape) => kinds.GetArrayType(elementType, shape);
            public string GetByReferenceType(string elementType) => kinds.GetByReferenceType(elementType);
            public string GetPointerType(string elementType) => kinds.GetPointerType(elementType);
            public string GetFunctionPointerType(MethodSignature<string> signature) => kinds.GetFunctionPointerType(signature);
            public string GetGenericMethodParameter(object? genericContext, int index) =>
                kinds.GetGenericMethodParameter(genericContext, index);
            public string GetGenericTypeParameter(object? genericContext, int index) =>
                kinds.GetGenericTypeParameter(genericContext, index);
            public string GetModifiedType(string modifier, string unmodifiedType, bool isRequired) =>
                kinds.GetModifiedType(modifier, unmodifiedType, isRequired);
            public string GetPinnedType(string elementType) => kinds.GetPinnedType(elementType);
        }

        /// <summary>A type, as far as a return needs it: nothing, a truth value, a number of some width, a reference — or
        /// something this does not mutate (a struct, an enum, a type parameter, a reference to one).</summary>
        private sealed class Kinds : ISignatureTypeProvider<string, object?>
        {
            public static readonly Kinds Instance = new();

            public string GetPrimitiveType(PrimitiveTypeCode code) => code switch
            {
                PrimitiveTypeCode.Void => "void",
                PrimitiveTypeCode.Boolean => "bool",
                PrimitiveTypeCode.Char or PrimitiveTypeCode.SByte or PrimitiveTypeCode.Byte or PrimitiveTypeCode.Int16 or
                    PrimitiveTypeCode.UInt16 or PrimitiveTypeCode.Int32 or PrimitiveTypeCode.UInt32 => "i4",
                PrimitiveTypeCode.Int64 or PrimitiveTypeCode.UInt64 => "i8",
                PrimitiveTypeCode.Single => "r4",
                PrimitiveTypeCode.Double => "r8",
                PrimitiveTypeCode.IntPtr or PrimitiveTypeCode.UIntPtr => "i",
                PrimitiveTypeCode.String or PrimitiveTypeCode.Object => "ref",
                _ => "skip",
            };

            public string GetTypeFromDefinition(MetadataReader reader, TypeDefinitionHandle handle, byte rawTypeKind) =>
                rawTypeKind == 0x11 ? "skip" : "ref";

            public string GetTypeFromReference(MetadataReader reader, TypeReferenceHandle handle, byte rawTypeKind) =>
                rawTypeKind == 0x11 ? "skip" : "ref";

            public string GetTypeFromSpecification(MetadataReader reader, object? context, TypeSpecificationHandle handle,
                                                    byte rawTypeKind) =>
                reader.GetTypeSpecification(handle).DecodeSignature(this, context);

            public string GetSZArrayType(string elementType) => "ref";
            public string GetArrayType(string elementType, ArrayShape shape) => "ref";
            public string GetByReferenceType(string elementType) => "skip";
            public string GetPointerType(string elementType) => "skip";
            public string GetFunctionPointerType(MethodSignature<string> signature) => "skip";
            public string GetGenericInstantiation(string genericType, ImmutableArray<string> typeArguments) => genericType;
            public string GetGenericMethodParameter(object? genericContext, int index) => "skip";
            public string GetGenericTypeParameter(object? genericContext, int index) => "skip";
            public string GetModifiedType(string modifier, string unmodifiedType, bool isRequired) => unmodifiedType;
            public string GetPinnedType(string elementType) => "skip";
        }
    }
}
