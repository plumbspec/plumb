using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection.Metadata;
using System.Runtime.InteropServices;

namespace PlumbSpec.Instrumenter
{
    /// <summary>
    /// The weave, carried out as the runtime compiles: each method's probes written into its
    /// instruction graph, in the build's own output.
    /// </summary>
    /// <remarks>
    /// <para>What to weave is declared by the adapter (<c>PLUMB_PLAN</c>): the tests assembly, the
    /// production assemblies, the entry points and the hand-off shims — and no token (dev07-1-3-sr03).
    /// Each module's tokens are read from the module as the runtime loads it, by the same
    /// <see cref="Planning"/> the adapter uses: another tool may rewrite the file on disk before the
    /// testhost starts — measured, Microsoft's coverage does — and a token read before then names
    /// something else. The probe's own tokens are minted through the runtime's metadata emitter and
    /// the graph is edited through the engine, so this composes with any other instrumenter.</para>
    /// <para>Interface pointers the engine hands out are not released — the prototype leaks one per
    /// call into it.</para>
    /// </remarks>
    internal static unsafe class Weave
    {
        private static readonly Guid IMetaDataEmit = new("BA3FEE4C-ECB9-4E41-83B7-183FA41CD859");
        private static readonly Guid IMetaDataEmit2 = new("F5DD9950-F693-42E6-830E-7B833E8146A9");
        private static readonly Guid IMetaDataAssemblyEmit = new("211EF15B-5317-4438-B196-DEC87B887693");
        private static readonly Guid IOperandInstruction = new("1F014299-F383-46CE-B7A6-1982C85F9FEA");

        private const int Call = 0x28, Callvirt = 0x6F, Newobj = 0x73, Ret = 0x2A, Jmp = 0x27,
                          Leave = 0xDD, Endfinally = 0xDC, Stloc = 0x10E, Ldloc = 0x10C,
                          Tailcall = 0x114, Ldstr = 0x72, Ldnull = 0x14, Ldarg0 = 0x02;

        private sealed class ModulePlan
        {
            public bool Production;
            public string File = "";
            public readonly Dictionary<int, string> Names = new();
            public readonly Dictionary<int, Change> Edits = new();
            public readonly Dictionary<int, string> Entries = new();
            public readonly HashSet<int> Steps = new();
            public readonly Dictionary<int, (bool Static, string Type, string Method)> Tests = new();
            public readonly List<(int Call, string Shim, byte[] Signature, byte[]? Instantiation)> Handoffs = new();
            public readonly HashSet<int> Calls = new();
            public readonly object Gate = new();
            public Tokens? Minted;
        }

        private sealed class Tokens
        {
            public int Ran, Reached, Enter, Exit, Resume, Suspend, Begin;
            public readonly Dictionary<int, int> Retarget = new();
        }

        /// <summary>What the adapter declared: read once, before the first module is asked about.</summary>
        private sealed class Declared
        {
            public string Tests = "";
            public readonly List<string> Production = new();
            public readonly HashSet<string> EntryPoints = new(StringComparer.Ordinal);
            public readonly Dictionary<string, (string Shim, Call Call)> Shims = new(StringComparer.Ordinal);
            public readonly Dictionary<(string Module, int Token), Change> Mutants = new();
        }

        /// <summary>
        /// One change to one method, as the worker wrote it (dev07-2-3): the instruction at an offset of the compiled code,
        /// what it must be, and what is put in its place, before it and after it, each as <c>ordinal[:operand]</c>.
        /// </summary>
        private sealed record Change(int Offset, int Expect, string? Replace, string[] Before, string[] After);

        private static readonly Declared Declaration = Read();
        private static readonly HashSet<string> Found = new(StringComparer.Ordinal);
        private static readonly ConcurrentDictionary<ulong, ModulePlan?> ByModule = new();

        private static Declared Read()
        {
            var declared = new Declared();
            ReadMutant(declared);
            var path = Environment.GetEnvironmentVariable("PLUMB_PLAN");
            if (string.IsNullOrEmpty(path) || !File.Exists(path)) return declared;
            foreach (var line in File.ReadAllLines(path))
            {
                var f = line.Split('\t');
                switch (f[0])
                {
                    case "tests": declared.Tests = f[1]; break;
                    case "production": declared.Production.Add(f[1]); break;
                    case "entrypoint": declared.EntryPoints.Add(f[1]); break;
                    case "shim": declared.Shims[f[1]] = (f[2], Enum.Parse<Call>(f[3])); break;
                }
            }
            return declared;
        }

        /// <summary>The mutant the worker applied for this run, if it did: one line, module and method token and the change.</summary>
        private static void ReadMutant(Declared declared)
        {
            var path = Environment.GetEnvironmentVariable("PLUMB_MUTANT");
            if (string.IsNullOrEmpty(path) || !File.Exists(path)) return;
            foreach (var line in File.ReadAllLines(path))
            {
                var f = line.Split('\t');
                if (f.Length != 7) continue;
                string[] List(string text) => text == "-" ? Array.Empty<string>() : text.Split(' ');
                declared.Mutants[(f[0], Convert.ToInt32(f[1], 16))] = new Change(
                    int.Parse(f[2], System.Globalization.CultureInfo.InvariantCulture), Convert.ToInt32(f[3], 16),
                    f[4] == "-" ? null : f[4], List(f[5]), List(f[6]));
                Log.Say($"mutant\t{f[0]}\t{f[1]}\t{f[2]}");
            }
        }

        /// <summary>
        /// The module's plan, read from the module as it was loaded: the file at its path now holds
        /// what the runtime loaded, whatever rewrote it first. Nothing for a module that is neither
        /// the tests nor production.
        /// </summary>
        private static ModulePlan? PlanFor(string path)
        {
            try
            {
                using var pe = new System.Reflection.PortableExecutable.PEReader(
                    File.OpenRead(path), System.Reflection.PortableExecutable.PEStreamOptions.PrefetchEntireImage);
                if (!pe.HasMetadata) return null;
                var md = pe.GetMetadataReader();
                if (!md.IsAssembly) return null;
                var isTests = string.Equals(Path.GetFileName(path), Declaration.Tests, StringComparison.Ordinal);
                var name = md.GetString(md.GetAssemblyDefinition().Name);
                if (!isTests && !Declaration.Production.Any(p => Planning.Matches(name, p))) return null;
                Planning.ModulePlan read;
                lock (Found) read = Planning.ForModule(pe, isTests, Declaration.EntryPoints, Found, Declaration.Shims);
                var plan = new ModulePlan { Production = !isTests, File = Path.GetFileName(path) };
                if (!isTests)
                    foreach (var (type, handle, def, _) in Planning.Methods(md))
                    {
                        var token = System.Reflection.Metadata.Ecma335.MetadataTokens.GetToken(handle);
                        plan.Names[token] = Members.Of(md, type, def);
                        if (Declaration.Mutants.TryGetValue((plan.File, token), out var change)) plan.Edits[token] = change;
                    }
                foreach (var (token, entry) in read.Entries) plan.Entries[token] = entry;
                plan.Steps.UnionWith(read.Steps);
                foreach (var (token, test) in read.Tests) plan.Tests[token] = test;
                plan.Calls.UnionWith(read.Calls);
                foreach (var site in read.Handoffs)
                    plan.Handoffs.Add((site.Call, site.Shim, site.ShimSignature,
                                       site.Instantiation is { } spec ? md.GetBlobBytes(spec) : null));
                // What the run reached, said as it is reached: the collector and the launcher read
                // this to know the instrument met the project, rather than assuming it did.
                Log.Say($"planned\t{path}\t{(isTests ? "tests" : "production")}\t{read.Entries.Count}");
                return plan;
            }
            catch (Exception failed) when (failed is IOException or BadImageFormatException or UnauthorizedAccessException)
            {
                Log.Say($"unread\t{path}\t{failed.Message}");
                return null;
            }
        }

        public static bool Wanted(void* method)
        {
            var (plan, token, _) = Find(method);
            if (plan == null) return false;
            return plan.Production || plan.Tests.ContainsKey(token) || plan.Steps.Contains(token) ||
                   plan.Calls.Contains(token);
        }

        /// <summary>Whether a mutant changes this method: one that does is not inlined, because an inlined copy is the
        /// original code.</summary>
        public static bool IsMutated(void* method)
        {
            var (plan, token, _) = Find(method);
            return plan != null && plan.Edits.ContainsKey(token);
        }

        /// <summary>Whether this method is production code the weave puts a probe in: one is not inlined, because an inlined
        /// copy is the original code, with no probe and no frame of its own to be a caller or a callee.</summary>
        public static bool IsWoven(void* method)
        {
            var (plan, _, _) = Find(method);
            return plan != null && plan.Production;
        }

        public static void Instrument(void* method)
        {
            var (plan, token, module) = Find(method);
            if (plan == null) return;
            var tokens = Mint(plan, module);
            void* graph, factory;
            Check(Out(method, 6, &graph), "IMethodInfo.GetInstructions");
            Check(Out(method, 32, &factory), "IMethodInfo.GetInstructionFactory");

            Retarget(graph, factory, tokens.Retarget);
            if (plan.Production && plan.Edits.TryGetValue(token, out var change))
                Mutate(graph, factory, change, tokens);
            if (plan.Production)
            {
                var member = plan.Names.TryGetValue(token, out var named) ? named : "";
                if (plan.Entries.TryGetValue(token, out var entry))
                    Wrap(method, graph, factory,
                         new[] { Token(factory, Ldstr, UserString(module, entry)), Token(factory, Call, tokens.Enter) },
                         tokens.Exit);
                else if (plan.Steps.Contains(token))
                    Wrap(method, graph, factory,
                         new[] { Token(factory, Ldstr, UserString(module, member)), Token(factory, Call, tokens.Ran),
                                 Token(factory, Call, tokens.Resume) }, tokens.Suspend);
                else
                    Prefix(graph, new[] { Token(factory, Ldstr, UserString(module, member)), Token(factory, Call, tokens.Ran) });
            }
            else if (plan.Steps.Contains(token))
                Wrap(method, graph, factory, new[] { Token(factory, Call, tokens.Resume) }, tokens.Suspend);
            else if (plan.Tests.TryGetValue(token, out var test))
                Prefix(graph, new[]
                {
                    // The instance, so a test inherited from a base class is named for the class it
                    // ran in, as VSTest names it; nothing for a static test.
                    Plain(factory, test.Static ? Ldnull : Ldarg0),
                    Token(factory, Ldstr, UserString(module, test.Type)),
                    Token(factory, Ldstr, UserString(module, test.Method)),
                    Token(factory, Call, tokens.Begin),
                });
        }

        private static (ModulePlan? Plan, int Token, IntPtr Module) Find(void* method)
        {
            void* module;
            Check(Out(method, 3, &module), "IMethodInfo.GetModuleInfo");
            ulong id;
            Check(Out(module, 11, &id), "IModuleInfo.GetModuleID");
            if (!ByModule.TryGetValue(id, out var plan))
            {
                char* path;
                Check(Out(module, 4, &path), "IModuleInfo.GetFullPath");
                ByModule[id] = plan = path == null ? null : PlanFor(new string(path));
            }
            int token = 0;
            if (plan != null) Check(Out(method, 10, &token), "IMethodInfo.GetMethodToken");
            return (plan, token, (IntPtr)module);
        }

        /// <summary>The prologue before the method's first instruction; nothing else moves.</summary>
        private static void Prefix(void* graph, IntPtr[] prologue)
        {
            void* first;
            Check(Out(graph, 4, &first), "IInstructionGraph.GetFirstInstruction");
            foreach (var p in prologue) Insert(graph, 13, first, (void*)p, "InsertBefore");
        }

        /// <summary>
        /// <c>prologue; try { body } finally { call exit }</c>, every <c>ret</c> made a <c>leave</c> to
        /// one shared return holding the result in a local the engine adds — the only way out of a
        /// protected region, and what closes the window on a throw as on a return.
        /// </summary>
        private static void Wrap(void* method, void* graph, void* factory, IntPtr[] prologue, int exit)
        {
            var instructions = Walk(graph);
            if (instructions.Any(i => OpCode(i) == Jmp))
                throw new InvalidOperationException("it uses `jmp`, which cannot leave a protected region");
            void* type;
            Check(Out(method, 22, &type), "IMethodInfo.GetReturnType");
            int element;
            Check(Out(type, 4, &element), "IType.GetCorElementType");
            if (element == 0x10) throw new InvalidOperationException("it returns by reference");
            var returns = element != 0x01;
            uint local = 0;
            if (returns)
            {
                void* locals;
                Check(Out(method, 7, &locals), "IMethodInfo.GetLocalVariables");
                Check(((delegate* unmanaged<void*, void*, uint*, int>)Com.Slot(locals, 6))(locals, type, &local),
                      "ILocalVariableCollection.AddLocal");
            }

            void* last;
            Check(Out(graph, 5, &last), "IInstructionGraph.GetLastInstruction");
            var leaveFor = Token(factory, Call, exit);
            var endFinally = Plain(factory, Endfinally);
            var end = returns ? UShort(factory, Ldloc, (ushort)local) : Plain(factory, Ret);
            Insert(graph, 14, last, (void*)leaveFor, "InsertAfter");
            Insert(graph, 14, (void*)leaveFor, (void*)endFinally, "InsertAfter");
            Insert(graph, 14, (void*)endFinally, (void*)end, "InsertAfter");
            if (returns) Insert(graph, 14, (void*)end, (void*)Plain(factory, Ret), "InsertAfter");

            foreach (var instruction in instructions)
            {
                var op = OpCode(instruction);
                if (op == Ret)
                {
                    var leave = Branch(factory, Leave, end);
                    Check(((delegate* unmanaged<void*, void*, void*, int>)Com.Slot(graph, 16))(
                        graph, (void*)instruction, (void*)leave), "IInstructionGraph.Replace");
                    if (returns)
                        Insert(graph, 15, (void*)leave, (void*)UShort(factory, Stloc, (ushort)local),
                               "InsertBeforeAndRetargetOffsets");
                }
                // `tail.` before a call followed by `ret`: a tail call cannot leave a protected region.
                else if (op == Tailcall)
                    Check(((delegate* unmanaged<void*, void*, int>)Com.Slot(graph, 17))(graph, (void*)instruction),
                          "IInstructionGraph.Remove");
            }

            void* tryFirst, tryLast;
            Check(Out(graph, 4, &tryFirst), "IInstructionGraph.GetFirstInstruction");
            Check(Out((void*)leaveFor, 21, &tryLast), "IInstruction.GetPreviousInstruction");
            foreach (var p in prologue) Insert(graph, 13, tryFirst, (void*)p, "InsertBefore");
            void* section, clause;
            Check(Out(method, 31, &section), "IMethodInfo.GetExceptionSection");
            Check(((delegate* unmanaged<void*, uint, void*, void*, void*, void*, void*, int, void**, int>)
                Com.Slot(section, 8))(section, 0x2, tryFirst, tryLast, (void*)leaveFor, (void*)endFinally,
                                      null, 0, &clause), "IExceptionSection.AddNewExceptionClause");
        }

        /// <summary>
        /// The mutant's change to this method (dev07-2-3): the instruction the worker named, found by the offset it had in the
        /// code the compiler wrote, must still be the one it expects; then what the worker asked is put before it, in place
        /// of it and after it. A call that says the test reached it goes in first, before anything the change does.
        /// </summary>
        private static void Mutate(void* graph, void* factory, Change change, Tokens tokens)
        {
            void* at;
            Check(((delegate* unmanaged<void*, uint, void**, int>)Com.Slot(graph, 11))(graph, (uint)change.Offset, &at),
                  "IInstructionGraph.GetInstructionAtOriginalOffset");
            // The engine may hold a jump in its long form where the compiler wrote the short one, so jumps are compared as one.
            if (at == null || Long(OpCode((IntPtr)at)) != Long(change.Expect))
            {
                var found = at == null ? "nothing" : $"0x{OpCode((IntPtr)at):x}";
                var said = $"the method is not the one the mutant was made from: at {change.Offset} it has {found} and the mutant "
                           + $"expects 0x{change.Expect:x}";
                // Said by name, never as a method left alone: a mutant that did not go in reads as one the tests survived.
                Log.Say($"unapplied\t{said}");
                throw new InvalidOperationException(said);
            }
            var first = true;
            var before = new List<IntPtr> { Token(factory, Call, tokens.Reached) };
            foreach (var spec in change.Before) before.Add(Made(factory, at, spec));
            foreach (var instruction in before)
            {
                Insert(graph, first ? 15 : 13, at, (void*)instruction, first ? "InsertBeforeAndRetargetOffsets" : "InsertBefore");
                first = false;
            }
            var last = at;
            if (change.Replace != null)
            {
                var replacement = (void*)Made(factory, at, change.Replace);
                Insert(graph, 13, at, replacement, "InsertBefore");
                Check(((delegate* unmanaged<void*, void*, int>)Com.Slot(graph, 17))(graph, at), "IInstructionGraph.Remove");
                last = replacement;
            }
            foreach (var spec in change.After)
            {
                var added = (void*)Made(factory, at, spec);
                Insert(graph, 14, last, added, "InsertAfter");
                last = added;
            }
        }

        /// <summary>A short jump as its long form, whose range is always enough: instructions put between a jump and where it
        /// goes may carry it out of reach of the short one.</summary>
        private static int Long(int ordinal) => ordinal >= 0x2B && ordinal <= 0x37 ? ordinal + 0x0D : ordinal;

        private static readonly Guid IBranchInstruction = new("73728F9D-B4B5-4149-8396-A79C4726636E");

        /// <summary>An instruction written <c>ordinal[:operand]</c>; <c>t</c> is a jump to where <paramref name="original"/> jumped.</summary>
        private static IntPtr Made(void* factory, void* original, string spec)
        {
            var parts = spec.Split(':');
            var opcode = Convert.ToInt32(parts[0], 16);
            if (parts.Length == 1) return Plain(factory, opcode);
            var kind = parts[1][0];
            var value = parts[1].Substring(1);
            var invariant = System.Globalization.CultureInfo.InvariantCulture;
            void* made;
            switch (kind)
            {
                case 'i':
                    Check(((delegate* unmanaged<void*, int, int, void**, int>)Com.Slot(factory, 6))(
                        factory, opcode, int.Parse(value, invariant), &made), "IInstructionFactory.CreateIntOperandInstruction");
                    return (IntPtr)made;
                case 'l':
                    Check(((delegate* unmanaged<void*, int, long, void**, int>)Com.Slot(factory, 7))(
                        factory, opcode, long.Parse(value, invariant), &made), "IInstructionFactory.CreateLongOperandInstruction");
                    return (IntPtr)made;
                case 'f':
                    Check(((delegate* unmanaged<void*, int, float, void**, int>)Com.Slot(factory, 8))(
                        factory, opcode, float.Parse(value, invariant), &made), "IInstructionFactory.CreateFloatOperandInstruction");
                    return (IntPtr)made;
                case 'd':
                    Check(((delegate* unmanaged<void*, int, double, void**, int>)Com.Slot(factory, 9))(
                        factory, opcode, double.Parse(value, invariant), &made), "IInstructionFactory.CreateDoubleOperandInstruction");
                    return (IntPtr)made;
                case 't':
                    void* branch;
                    Check(Query(original, IBranchInstruction, &branch), "QueryInterface(IBranchInstruction)");
                    void* target;
                    Check(Out(branch, 5, &target), "IBranchInstruction.GetBranchTarget");
                    return Branch(factory, Long(opcode), (IntPtr)target);
                default:
                    throw new InvalidOperationException("an instruction the mutant names is not one this reads: " + spec);
            }
        }

        /// <summary>Each call to a hand-off primitive made a call to the shim that stands in for it
        /// (dev07-1-4-sr2): the stack is the same either way.</summary>
        private static void Retarget(void* graph, void* factory, Dictionary<int, int> retarget)
        {
            if (retarget.Count == 0) return;
            foreach (var instruction in Walk(graph))
            {
                var op = OpCode(instruction);
                if (op != Call && op != Callvirt && op != Newobj) continue;
                void* operand;
                if (Query((void*)instruction, IOperandInstruction, &operand) < 0) continue;
                int token;
                Check(((delegate* unmanaged<void*, uint, byte*, int>)Com.Slot(operand, 4))(operand, 4, (byte*)&token),
                      "IOperandInstruction.GetOperandValue");
                if (!retarget.TryGetValue(token, out var shim)) continue;
                Check(((delegate* unmanaged<void*, void*, void*, int>)Com.Slot(graph, 16))(
                    graph, (void*)instruction, (void*)Token(factory, Call, shim)), "IInstructionGraph.Replace");
            }
        }

        /// <summary>The probe's members, and every shim the plan names, as tokens in this module —
        /// minted once, through the runtime's own metadata emitter.</summary>
        private static Tokens Mint(ModulePlan plan, IntPtr moduleHandle)
        {
            lock (plan.Gate)
            {
                if (plan.Minted != null) return plan.Minted;
                var module = (void*)moduleHandle;
                var emit = Emitter(module, IMetaDataEmit);
                void* assemblyUnknown, assemblyEmit;
                Check(Out(module, 10, &assemblyUnknown), "IModuleInfo.GetMetaDataAssemblyEmit");
                Check(Query(assemblyUnknown, IMetaDataAssemblyEmit, &assemblyEmit), "QueryInterface(IMetaDataAssemblyEmit)");
                var version = new AssemblyMetadata { Major = 1 };
                int assemblyRef;
                fixed (char* assembly = "PlumbSpec.Adapter")
                    Check(((delegate* unmanaged<void*, void*, uint, char*, AssemblyMetadata*, void*, uint, uint, int*, int>)
                        Com.Slot(assemblyEmit, 4))(assemblyEmit, null, 0, assembly, &version, null, 0, 0, &assemblyRef),
                        "IMetaDataAssemblyEmit.DefineAssemblyRef");
                var probe = TypeRef(emit, assemblyRef, "PlumbSpec.Probe");
                var tokens = new Tokens
                {
                    Ran = MemberRef(emit, probe, "Ran", new byte[] { 0x00, 0x01, 0x01, 0x0E }),
                    Reached = MemberRef(emit, probe, "Reached", new byte[] { 0x00, 0x00, 0x01 }),
                    Enter = MemberRef(emit, probe, "Enter", new byte[] { 0x00, 0x01, 0x01, 0x0E }),
                    Exit = MemberRef(emit, probe, "Exit", new byte[] { 0x00, 0x00, 0x01 }),
                    Resume = MemberRef(emit, probe, "Resume", new byte[] { 0x00, 0x00, 0x01 }),
                    Suspend = MemberRef(emit, probe, "Suspend", new byte[] { 0x00, 0x00, 0x01 }),
                    Begin = MemberRef(emit, probe, "Begin", new byte[] { 0x00, 0x03, 0x01, 0x1C, 0x0E, 0x0E }),
                };
                if (plan.Handoffs.Count > 0)
                {
                    var homes = new Dictionary<string, int>(StringComparer.Ordinal);
                    var emit2 = Emitter(module, IMetaDataEmit2);
                    var shims = new Dictionary<string, int>(StringComparer.Ordinal);
                    foreach (var (call, shim, signature, instantiation) in plan.Handoffs)
                    {
                        var key = shim + Convert.ToHexString(signature);
                        if (!shims.TryGetValue(key, out var reference))
                        {
                            // A shim is named for the type it is in and its own name: `Handoff.Run`, `Reads.ReadAllText`.
                            var dot = shim.IndexOf('.');
                            var home = shim.Substring(0, dot);
                            if (!homes.TryGetValue(home, out var type))
                                homes[home] = type = TypeRef(emit, assemblyRef, "PlumbSpec." + home);
                            shims[key] = reference = MemberRef(emit, type, shim.Substring(dot + 1), signature);
                        }
                        tokens.Retarget[call] = instantiation == null ? reference : MethodSpec(emit2, reference, instantiation);
                    }
                }
                return plan.Minted = tokens;
            }
        }

        private static void* Emitter(void* module, Guid iid)
        {
            void* unknown, emit;
            Check(Out(module, 9, &unknown), "IModuleInfo.GetMetaDataEmit");
            Check(Query(unknown, iid, &emit), "QueryInterface(IMetaDataEmit)");
            return emit;
        }

        private static int TypeRef(void* emit, int scope, string name)
        {
            int token;
            fixed (char* type = name)
                Check(((delegate* unmanaged<void*, int, char*, int*, int>)Com.Slot(emit, 12))(emit, scope, type, &token),
                      "IMetaDataEmit.DefineTypeRefByName");
            return token;
        }

        private static int MemberRef(void* emit, int typeRef, string name, byte[] signature)
        {
            int token;
            fixed (char* member = name)
            fixed (byte* sig = signature)
                Check(((delegate* unmanaged<void*, int, char*, byte*, uint, int*, int>)Com.Slot(emit, 14))(
                    emit, typeRef, member, sig, (uint)signature.Length, &token), "IMetaDataEmit.DefineMemberRef");
            return token;
        }

        private static int MethodSpec(void* emit2, int method, byte[] instantiation)
        {
            int token;
            fixed (byte* sig = instantiation)
                Check(((delegate* unmanaged<void*, int, byte*, uint, int*, int>)Com.Slot(emit2, 52))(
                    emit2, method, sig, (uint)instantiation.Length, &token), "IMetaDataEmit2.DefineMethodSpec");
            return token;
        }

        private static int UserString(IntPtr module, string value)
        {
            var emit = Emitter((void*)module, IMetaDataEmit);
            int token;
            fixed (char* text = value)
                Check(((delegate* unmanaged<void*, char*, uint, int*, int>)Com.Slot(emit, 28))(
                    emit, text, (uint)value.Length, &token), "IMetaDataEmit.DefineUserString");
            return token;
        }

        private static List<IntPtr> Walk(void* graph)
        {
            var all = new List<IntPtr>();
            void* at;
            Check(Out(graph, 4, &at), "IInstructionGraph.GetFirstInstruction");
            while (at != null)
            {
                all.Add((IntPtr)at);
                void* next = null;
                if (Out(at, 20, &next) != Com.S_OK) break;
                at = next;
            }
            return all;
        }

        private static int OpCode(IntPtr instruction)
        {
            int op;
            Check(Out((void*)instruction, 6, &op), "IInstruction.GetOpCode");
            return op;
        }

        private static void Insert(void* graph, int slot, void* at, void* instruction, string what) =>
            Check(((delegate* unmanaged<void*, void*, void*, int>)Com.Slot(graph, slot))(graph, at, instruction),
                  "IInstructionGraph." + what);

        private static IntPtr Token(void* factory, int opcode, int token)
        {
            void* instruction;
            Check(((delegate* unmanaged<void*, int, int, void**, int>)Com.Slot(factory, 10))(
                factory, opcode, token, &instruction), "IInstructionFactory.CreateTokenOperandInstruction");
            return (IntPtr)instruction;
        }

        private static IntPtr Plain(void* factory, int opcode)
        {
            void* instruction;
            Check(((delegate* unmanaged<void*, int, void**, int>)Com.Slot(factory, 3))(factory, opcode, &instruction),
                  "IInstructionFactory.CreateInstruction");
            return (IntPtr)instruction;
        }

        private static IntPtr UShort(void* factory, int opcode, ushort operand)
        {
            void* instruction;
            Check(((delegate* unmanaged<void*, int, ushort, void**, int>)Com.Slot(factory, 5))(
                factory, opcode, operand, &instruction), "IInstructionFactory.CreateUShortOperandInstruction");
            return (IntPtr)instruction;
        }

        private static IntPtr Branch(void* factory, int opcode, IntPtr target)
        {
            void* instruction;
            Check(((delegate* unmanaged<void*, int, void*, void**, int>)Com.Slot(factory, 11))(
                factory, opcode, (void*)target, &instruction), "IInstructionFactory.CreateBranchInstruction");
            return (IntPtr)instruction;
        }

        public static string FullName(void* method)
        {
            char* name;
            Check(((delegate* unmanaged<void*, char**, int>)Com.Slot(method, 5))(method, &name),
                  "IMethodInfo.GetFullName");
            return name == null ? "" : new string(name);
        }

        private static int Out(void* self, int slot, void* result) =>
            ((delegate* unmanaged<void*, void*, int>)Com.Slot(self, slot))(self, result);

        private static int Query(void* self, Guid iid, void** result) =>
            ((delegate* unmanaged<void*, Guid*, void**, int>)Com.Slot(self, 0))(self, &iid, result);

        private static void Check(int hr, string what)
        {
            if (hr < 0) throw new InvalidOperationException($"{what} failed: 0x{hr:x8}");
        }

        /// <summary>ASSEMBLYMETADATA (cor.h), laid out as the runtime reads it on a 64-bit platform.</summary>
        [StructLayout(LayoutKind.Sequential)]
        private struct AssemblyMetadata
        {
            public ushort Major, Minor, Build, Revision;
            public char* Locale;
            public uint LocaleLength;
            public uint* Processors;
            public uint ProcessorCount;
            public void* OperatingSystems;
            public uint OperatingSystemCount;
        }
    }
}
