using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;

namespace PlumbSpec.Mutation
{
    /// <summary>A request a handler will not serve, with the code the wire names for it (usually invalid params).</summary>
    internal sealed class Refused : Exception
    {
        public long Code { get; }

        public Refused(string message, long code = WireServer.InvalidParams) : base(message) => Code = code;
    }

    /// <summary>A site as the wire spells it.</summary>
    internal sealed record WireSite(string Kind, string Member, string File, long Line, long Position,
                                    string? Relation, string? Returned, bool Binds)
    {
        public Dictionary<string, object?> ToWire()
        {
            var written = new Dictionary<string, object?>
            {
                ["kind"] = Kind, ["member"] = Member, ["file"] = File, ["line"] = Line, ["position"] = Position,
            };
            if (Relation != null) written["relation"] = Relation;
            if (Returned != null) written["returned"] = Returned;
            if (Binds) written["binds"] = true;
            return written;
        }
    }

    /// <summary>What a client asked a worker to change, and how.</summary>
    internal sealed record WireMutation(string Operator, WireSite Site, string Instruction, string? To);

    /// <summary>What a trial reported. <c>Reached</c> is null where the worker does not say.</summary>
    internal sealed record TrialResults(ISet<string> Noticed, ISet<string> Unfinished, ISet<string> Unstarted,
                                        ISet<string>? Reached);

    /// <summary>A mutant that can be put where the tests will find it, and taken away again.</summary>
    internal interface IApplied
    {
        void Apply();

        /// <summary>Always safe, and the end of it: what is not applied has nothing to put back, and what is gone has
        /// nothing to say.</summary>
        void Revert();
    }

    /// <summary>What only the language knows. It is given values and returns values, and never reads or writes a line
    /// of JSON.</summary>
    internal interface IMutationHandler
    {
        string Name { get; }
        string Language { get; }

        /// <summary>The wire names of the instructions it can render.</summary>
        IReadOnlyList<string> Instructions { get; }

        /// <summary>Told where the project is, once. Refuse a folder it cannot work in.</summary>
        void Open(string root);

        /// <summary>The sites of these members, each numbered by its file and never by what was asked about.</summary>
        IReadOnlyList<WireSite> Sites(IReadOnlyList<string> scope);

        /// <summary>The mutant, or null where the project cannot build it. Touches nothing in the project.</summary>
        IApplied? Prepare(WireMutation mutation);

        /// <summary>Run the tests against the applied mutant; return early if <paramref name="stop"/> is set (the
        /// answer is then never read).</summary>
        TrialResults Trial(IApplied mutant, IReadOnlyList<string> tests, IReadOnlyList<IReadOnlyList<string>> groups,
                           long? boundMs, CancellationToken stop);
    }

    /// <summary>
    /// A worker's side of the mutation wire, for a language written in C#: everything but the language.
    /// </summary>
    /// <remarks>
    /// The protocol and nothing of any language, as <c>plumb.mutationserve</c> is for Python and
    /// <c>org.plumbspec.WireServer</c> for Java, and held to the same suite (<c>tests/wire_conformance.py</c>): it reads
    /// and answers a line at a time, refuses what is malformed by the code the suite names, keeps the table of mutants
    /// and the rule that one is applied at a time, answers each request once, stops a trial when it is cancelled, and
    /// puts the project back when it is told to shut down or its input closes. A request is read on one thread so a
    /// <c>cancel</c> is seen while a trial runs; everything else waits its turn on another.
    /// </remarks>
    internal sealed class WireServer
    {
        public const long Protocol = 1;
        public const long ParseError = -32700, InvalidRequest = -32600, NoSuchMethod = -32601, InvalidParams = -32602,
                          InternalError = -32603, NotInitialized = -32002, Cancelled = -32800;

        private static readonly TimeSpan Drain = TimeSpan.FromSeconds(30);
        private static readonly string[] Relations = { "==", "!=", "<", ">=", ">", "<=", "in", "not in", "is", "is not" };
        private static readonly string[] Kinds = { "comparison", "branch", "return" };
        private static readonly string[] Returns = { "boolean", "numeric", "other", "nothing" };
        private static readonly string[] Instructions =
            { "replace_relation", "negate_condition", "never_match", "negate_value", "next_value", "no_value", "some_value" };

        private readonly IMutationHandler handler;
        private readonly TextReader source;
        private readonly Stream sink;
        private readonly object writing = new();
        private readonly object guard = new();
        private readonly BlockingCollection<object?[]> work = new();
        private readonly ConcurrentDictionary<string, CancellationTokenSource> cancelled = new();
        private readonly ManualResetEventSlim finished = new(false);
        private string? root;
        private readonly Dictionary<string, (WireMutation Mutation, IApplied Mutant)> mutants = new();
        private string? applied;
        private long issued;
        private volatile string? running;

        public WireServer(IMutationHandler handler, TextReader source, Stream sink)
        {
            this.handler = handler;
            this.source = source;
            this.sink = sink;
        }

        /// <summary>Serve on this process's own input and output. The protocol takes a private copy of standard output, and
        /// anything else that prints, a test among it, lands on standard error where a client logs it and not in the
        /// protocol.</summary>
        public static int ServeStdio(IMutationHandler handler)
        {
            var protocol = Console.OpenStandardOutput();
            var input = new StreamReader(Console.OpenStandardInput(), new UTF8Encoding(false), false, 1 << 16);
            Console.SetOut(Console.Error);
            // A Ctrl-C belongs to the client, which cancels and then closes us.
            Console.CancelKeyPress += (_, e) => e.Cancel = true;
            return new WireServer(handler, input, protocol).Serve();
        }

        // ---- the two threads -----------------------------------------------------------------------------------------

        public int Serve()
        {
            var executor = new Thread(Execute) { IsBackground = true, Name = "wire-executor" };
            executor.Start();
            var over = false;
            for (string? line; !over && (line = source.ReadLine()) != null;)
            {
                Read(line.Trim());
                over = finished.IsSet;
            }
            if (!over)
            {
                // The input closed: a lease that has run out. What is running is stopped, because nobody is left to read
                // it; what was already sent and has not begun is still answered, as a client that wrote its requests and
                // closed expects.
                var serving = running;
                if (serving != null && cancelled.TryGetValue(serving, out var event_)) event_.Cancel();
                work.Add(Array.Empty<object?>());
            }
            finished.Wait(Drain);
            PutBack(null);
            lock (guard)
            {
                foreach (var held in mutants.Values.ToList()) held.Mutant.Revert();
                mutants.Clear();
            }
            return 0;
        }

        private void Read(string raw)
        {
            if (raw.Length == 0) return;
            object? parsed;
            try
            {
                parsed = WireJson.Parse(raw);
            }
            catch (WireJson.Malformed)
            {
                Error(null, ParseError, "not JSON");
                return;
            }
            if (parsed is not Dictionary<string, object?> message)
            {
                Error(null, InvalidRequest, "a request is an object");
                return;
            }
            message.TryGetValue("method", out var method);
            message.TryGetValue("id", out var id);
            var wellFormedId = id is long || id is string;
            if (method is not string name || (message.ContainsKey("id") && id != null && !wellFormedId))
            {
                Error(wellFormedId ? id : null, InvalidRequest, "not a request");
                return;
            }
            if (name == "cancel")
            {
                message.TryGetValue("params", out var parameters);
                object? which = null;
                if (parameters is Dictionary<string, object?> given) given.TryGetValue("id", out which);
                if (cancelled.TryGetValue(WireJson.Write(which), out var event_)) event_.Cancel();
                return;
            }
            if (message.ContainsKey("id")) cancelled[WireJson.Write(id)] = new CancellationTokenSource();
            work.Add(new object?[] { message, name, id });
        }

        private void Execute()
        {
            while (true)
            {
                var item = work.Take();
                if (item.Length == 0)
                {
                    finished.Set();
                    return;
                }
                var message = (Dictionary<string, object?>)item[0]!;
                var method = (string)item[1]!;
                var id = item[2];
                var asked = message.ContainsKey("id");
                running = asked ? WireJson.Write(id) : null;
                try
                {
                    message.TryGetValue("params", out var parameters);
                    if (!message.ContainsKey("params")) parameters = new Dictionary<string, object?>();
                    if (parameters is not Dictionary<string, object?> given) throw new Refused("params is an object");
                    var result = Dispatch(method, given, id);
                    if (asked) Answer(id, result);
                }
                catch (Refused refusal)
                {
                    if (asked) Error(id, refusal.Code, refusal.Message);
                }
                catch (Exception failure)   // a handler's bug is the request's failure, and the worker goes on
                {
                    if (asked) Error(id, InternalError, failure.GetType().Name + ": " + failure.Message);
                }
                finally
                {
                    if (asked && cancelled.TryRemove(WireJson.Write(id), out var done)) done.Dispose();
                }
                if (method == "shutdown")
                {
                    finished.Set();
                    return;
                }
            }
        }

        // ---- what a request means ------------------------------------------------------------------------------------

        private object Dispatch(string method, Dictionary<string, object?> parameters, object? id)
        {
            if (method == "initialize") return Initialize(parameters);
            if (method == "shutdown")
            {
                PutBack(null);
                return new Dictionary<string, object?>();
            }
            if (root == null) throw new Refused("initialize first", NotInitialized);
            return method switch
            {
                "sites" => Sites(parameters),
                "mutant.prepare" => Prepare(parameters),
                "mutant.apply" => Apply(parameters),
                "mutant.revert" => Revert(parameters),
                "mutant.trial" => Trial(parameters, id),
                _ => throw new Refused("no method " + method, NoSuchMethod),
            };
        }

        private object Initialize(Dictionary<string, object?> parameters)
        {
            if (root != null) throw new Refused("already initialized", InvalidRequest);
            string asked;
            try
            {
                asked = Path.GetFullPath(NeedText(parameters, "root"));
            }
            catch (Exception nameless) when (nameless is ArgumentException or NotSupportedException or PathTooLongException)
            {
                throw new Refused("root is not a folder");
            }
            if (!Directory.Exists(asked)) throw new Refused("root is not a folder");
            handler.Open(asked);
            root = asked;
            return new Dictionary<string, object?>
            {
                ["protocol"] = Protocol,
                ["worker"] = new Dictionary<string, object?> { ["name"] = handler.Name, ["language"] = handler.Language },
                ["capabilities"] = new Dictionary<string, object?>
                {
                    ["instructions"] = handler.Instructions.ToList(), ["concurrency"] = 1L,
                },
            };
        }

        private object Sites(Dictionary<string, object?> parameters)
        {
            var written = handler.Sites(Names(parameters, "scope")).Select(s => (object)s.ToWire()).ToList();
            return new Dictionary<string, object?> { ["sites"] = written };
        }

        private object Prepare(Dictionary<string, object?> parameters)
        {
            var mutation = ReadMutation(NeedMap(parameters, "mutation"));
            if (!handler.Instructions.Contains(mutation.Instruction))
                throw new Refused("this worker cannot render " + mutation.Instruction);
            Inside(mutation.Site.File);
            var mutant = handler.Prepare(mutation);
            if (mutant == null) return new Dictionary<string, object?> { ["built"] = false };
            string handle;
            lock (guard)
            {
                handle = "m" + ++issued;
                mutants[handle] = (mutation, mutant);
            }
            return new Dictionary<string, object?> { ["built"] = true, ["mutant"] = handle };
        }

        /// <summary>A mutation changes a file of the project and no other, whatever it is told: a path is written with
        /// <c>/</c>, and what it names, followed through any link, is a file beneath the project's root.</summary>
        private void Inside(string name)
        {
            const string refusal = "a mutation names a file inside the project";
            if (name.Contains('\\') || name.Length == 0) throw new Refused(refusal);
            string path;
            try
            {
                path = Path.GetFullPath(Path.Combine(root!, name));
            }
            catch (Exception nameless) when (nameless is ArgumentException or NotSupportedException or PathTooLongException)
            {
                throw new Refused(refusal);
            }
            var folder = root!.TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
            if (!File.Exists(path) || !path.StartsWith(folder, StringComparison.Ordinal)) throw new Refused(refusal);
            var target = new FileInfo(path).ResolveLinkTarget(true);
            if (target != null && !target.FullName.StartsWith(folder, StringComparison.Ordinal)) throw new Refused(refusal);
        }

        private string Known(Dictionary<string, object?> parameters)
        {
            var handle = NeedText(parameters, "mutant");
            lock (guard)
            {
                if (!mutants.ContainsKey(handle)) throw new Refused("no such mutant");
            }
            return handle;
        }

        private object Apply(Dictionary<string, object?> parameters)
        {
            var handle = Known(parameters);
            IApplied mutant;
            lock (guard)
            {
                if (applied != null) throw new Refused("a mutant is applied already", InvalidRequest);
                applied = handle;                  // before it goes down, so a failure part-way is still put back
                mutant = mutants[handle].Mutant;
            }
            mutant.Apply();
            return new Dictionary<string, object?>();
        }

        private object Revert(Dictionary<string, object?> parameters)
        {
            PutBack(NeedText(parameters, "mutant"));
            return new Dictionary<string, object?>();
        }

        /// <summary>Always safe: what is not applied has nothing to put back, and what is gone has nothing to say.</summary>
        private void PutBack(string? handle)
        {
            IApplied? gone = null;
            lock (guard)
            {
                if (handle != null && handle != applied)
                {
                    if (mutants.Remove(handle, out var held)) gone = held.Mutant;
                }
                else if (applied != null)
                {
                    mutants.Remove(applied, out var held);
                    gone = held.Mutant;
                    applied = null;
                }
            }
            gone?.Revert();
        }

        private object Trial(Dictionary<string, object?> parameters, object? id)
        {
            var handle = Known(parameters);
            var tests = Names(parameters, "tests");
            parameters.TryGetValue("groups", out var written);
            if (written != null && written is not List<object?>) throw new Refused("groups must be a list of lists of names");
            var groups = new List<IReadOnlyList<string>>();
            if (written is List<object?> each)
                foreach (var group in each) groups.Add(Names(new Dictionary<string, object?> { ["group"] = group }, "group"));
            parameters.TryGetValue("bound_ms", out var bound);
            if (bound != null && (bound is not long milliseconds || milliseconds < 0))
                throw new Refused("bound_ms must be a number of milliseconds");
            IApplied mutant;
            lock (guard)
            {
                if (handle != applied) throw new Refused("the mutant is not applied", InvalidRequest);
                mutant = mutants[handle].Mutant;
            }
            var stop = cancelled.TryGetValue(WireJson.Write(id), out var event_) ? event_.Token : CancellationToken.None;
            var results = handler.Trial(mutant, tests, groups, (long?)bound, stop);
            if (stop.IsCancellationRequested) return new Dictionary<string, object?>();
            var asked = new HashSet<string>(tests, StringComparer.Ordinal);
            var answer = new Dictionary<string, object?>
            {
                ["noticed"] = Within(tests, results.Noticed),
                ["unfinished"] = Within(tests, results.Unfinished),
                ["unstarted"] = Within(tests, results.Unstarted),
            };
            if (results.Reached != null) answer["reached"] = Within(tests, results.Reached);
            return answer;
        }

        /// <summary>What was reported, drawn from what was asked, in the order it was asked and each once.</summary>
        private static List<object?> Within(IReadOnlyList<string> asked, ISet<string> reported)
        {
            var kept = new List<object?>();
            var seen = new HashSet<string>(StringComparer.Ordinal);
            foreach (var test in asked)
                if (reported.Contains(test) && seen.Add(test)) kept.Add(test);
            return kept;
        }

        // ---- reading what a client sent ------------------------------------------------------------------------------

        private static string NeedText(Dictionary<string, object?> parameters, string key) =>
            parameters.TryGetValue(key, out var value) && value is string text ? text : throw new Refused(key + " must be str");

        private static Dictionary<string, object?> NeedMap(Dictionary<string, object?> parameters, string key) =>
            parameters.TryGetValue(key, out var value) && value is Dictionary<string, object?> map
                ? map : throw new Refused(key + " must be dict");

        private static List<string> Names(Dictionary<string, object?> parameters, string key)
        {
            if (!parameters.TryGetValue(key, out var value) || value is not List<object?> list)
                throw new Refused(key + " must be a list of names");
            var found = new List<string>();
            foreach (var item in list)
            {
                if (item is not string name) throw new Refused(key + " must be a list of names");
                found.Add(name);
            }
            return found;
        }

        private static WireMutation ReadMutation(Dictionary<string, object?> written)
        {
            written.TryGetValue("operator", out var op);
            written.TryGetValue("site", out var siteWritten);
            var site = ReadSite(siteWritten);
            if (op is not string operatorName || operatorName.Length == 0 || site == null)
                throw new Refused("a mutation names its operator and the site it changes");
            written.TryGetValue("instruction", out var instruction);
            object? kind = null;
            if (instruction is Dictionary<string, object?> described) described.TryGetValue("type", out kind);
            if (kind is not string type || !Instructions.Contains(type)) throw new Refused("no instruction " + kind);
            string? to = null;
            if (type == "replace_relation")
            {
                ((Dictionary<string, object?>)instruction!).TryGetValue("to", out var relation);
                if (relation is not string text || !Relations.Contains(text))
                    throw new Refused("replace_relation to " + relation + ", which is no relation");
                to = text;
            }
            return new WireMutation(operatorName, site, type, to);
        }

        /// <summary>A site as a client wrote it, or null where it is not one. A relation or a return it does not know is
        /// left off.</summary>
        private static WireSite? ReadSite(object? written)
        {
            if (written is not Dictionary<string, object?> map) return null;
            map.TryGetValue("kind", out var kind);
            map.TryGetValue("member", out var member);
            map.TryGetValue("file", out var file);
            map.TryGetValue("line", out var line);
            map.TryGetValue("position", out var position);
            map.TryGetValue("relation", out var relation);
            map.TryGetValue("returned", out var returned);
            map.TryGetValue("binds", out var binds);
            if (kind is not string k || !Kinds.Contains(k) || member is not string m || file is not string f) return null;
            if (line is not long l || position is not long p) return null;
            return new WireSite(k, m, f, l, p,
                relation is string r && Relations.Contains(r) ? r : null,
                returned is string t && Returns.Contains(t) ? t : null, binds is true);
        }

        // ---- speaking ------------------------------------------------------------------------------------------------

        private void Answer(object? id, object result)
        {
            var body = new Dictionary<string, object?> { ["jsonrpc"] = "2.0", ["id"] = id };
            if (cancelled.TryGetValue(WireJson.Write(id), out var cut) && cut.IsCancellationRequested)
                body["error"] = Failure(Cancelled, "cancelled");
            else body["result"] = result;
            Send(body);
        }

        private void Error(object? id, long code, string message) =>
            Send(new Dictionary<string, object?> { ["jsonrpc"] = "2.0", ["id"] = id, ["error"] = Failure(code, message) });

        private static Dictionary<string, object?> Failure(long code, string message) =>
            new() { ["code"] = code, ["message"] = message };

        private void Send(Dictionary<string, object?> body)
        {
            var bytes = new UTF8Encoding(false).GetBytes(WireJson.Write(body) + "\n");
            lock (writing)
            {
                sink.Write(bytes, 0, bytes.Length);
                sink.Flush();
            }
        }
    }
}
