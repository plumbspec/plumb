using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection.Metadata;
using System.Reflection.PortableExecutable;
using System.Text;
using System.Threading;

namespace PlumbSpec.Mutation
{
    /// <summary>
    /// What the launcher tells the worker, in a file of tab-separated lines: the folder the build wrote, the production
    /// assemblies by name, the two files the test run and the worker speak through, and the command that runs the tests.
    /// </summary>
    internal sealed record WorkerSettings(string Output, IReadOnlyList<string> Production, string MutantFile,
                                          string ProgressFile, string Log, string InstrumenterLog, string WorkingDirectory,
                                          IReadOnlyList<string> Run)
    {
        public static WorkerSettings Read(string path)
        {
            string One(string key) =>
                Lines(path, key).FirstOrDefault() ?? throw new InvalidDataException($"{path} does not name `{key}`");
            return new WorkerSettings(One("output"), Lines(path, "production").ToList(), One("mutant"), One("progress"),
                                      One("log"), One("instrumenter"), One("cwd"), Lines(path, "run").ToList());
        }

        private static IEnumerable<string> Lines(string path, string key) =>
            File.ReadLines(path).Select(l => l.Split('\t', 2)).Where(f => f.Length == 2 && f[0] == key).Select(f => f[1]);
    }

    /// <summary>
    /// The .NET side of the mutation wire (dev07-2-3): the sites of the compiled production code, a mutant that is a few
    /// instructions changed as the runtime compiles a method, and a trial that is a test run against it.
    /// </summary>
    /// <remarks>
    /// <para><b>Nothing of the project is written to, and nothing is built.</b> A mutant is a line in a file that the
    /// instrumenter in the testhost reads when it starts (<c>mutant</c> in the settings), naming a method and an
    /// instruction in it; applying it is writing that line and reverting it is removing it. The tests run on the
    /// assemblies the build already wrote, as they are.</para>
    /// <para>A trial is one <c>dotnet test</c> over the asked tests, whose collector says each test's start and end in the
    /// <c>progress</c> file as it happens. The run is stopped by killing it, tests and all, when the bound is reached or the
    /// request is cancelled, and what was started and not ended is what was still running.</para>
    /// </remarks>
    internal sealed class MutationWorker : IMutationHandler
    {
        private readonly WorkerSettings settings;
        private string root = "";
        private List<IlSite>? sites;
        private string sitesFrom = "";

        public MutationWorker(WorkerSettings settings) => this.settings = settings;

        public static int Run(string settingsFile) => WireServer.ServeStdio(new MutationWorker(WorkerSettings.Read(settingsFile)));

        public string Name => "plumb-dotnet";
        public string Language => "csharp";
        public IReadOnlyList<string> Instructions => Edits.Declared;

        public void Open(string folder)
        {
            root = folder;
            if (!Directory.Exists(settings.Output)) throw new Refused("the build's output is not there: " + settings.Output);
        }

        // ---- sites ---------------------------------------------------------------------------------------------------

        public IReadOnlyList<WireSite> Sites(IReadOnlyList<string> scope)
        {
            var wanted = new HashSet<string>(scope, StringComparer.Ordinal);
            return Found().Where(s => wanted.Contains(s.Wire.Member)).Select(s => s.Wire).ToList();
        }

        /// <summary>The sites as the build left them, read again only where an assembly has changed since they were.</summary>
        private List<IlSite> Found()
        {
            var modules = Modules();
            var stamp = string.Join("|", modules.Select(m =>
            {
                var info = new FileInfo(m);
                return $"{m}:{info.Length}:{info.LastWriteTimeUtc.Ticks}";
            }));
            if (sites == null || stamp != sitesFrom)
            {
                sites = IlSites.Find(root, modules);
                sitesFrom = stamp;
            }
            return sites;
        }

        private List<string> Modules()
        {
            var found = new List<string>();
            foreach (var path in Directory.EnumerateFiles(settings.Output, "*.dll"))
            {
                try
                {
                    using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
                    using var pe = new PEReader(stream);
                    if (!pe.HasMetadata) continue;
                    var md = pe.GetMetadataReader();
                    if (!md.IsAssembly) continue;
                    var name = md.GetString(md.GetAssemblyDefinition().Name);
                    if (settings.Production.Any(p => Planning.Matches(name, p))) found.Add(path);
                }
                catch (BadImageFormatException)
                {
                    // Not a managed assembly: not production.
                }
            }
            return found;
        }

        // ---- a mutant ------------------------------------------------------------------------------------------------

        public IApplied? Prepare(WireMutation mutation)
        {
            var site = Found().FirstOrDefault(s => Same(s.Wire, mutation.Site));
            if (site == null)
                throw new Refused("a mutation made from a reading that has gone stale: no such site in the build");
            var edit = Edits.Render(site, mutation.Instruction, mutation.To);
            return edit == null ? null : new Placed(settings.MutantFile, edit.ToLine(site));
        }

        private static bool Same(WireSite found, WireSite asked) =>
            found.Kind == asked.Kind && found.Member == asked.Member && found.File == asked.File && found.Line == asked.Line &&
            found.Position == asked.Position && found.Relation == asked.Relation && found.Returned == asked.Returned;

        /// <summary>A mutant applied is one line in the file the testhost's instrumenter reads as it starts.</summary>
        private sealed class Placed : IApplied
        {
            private readonly string path, line;

            public Placed(string path, string line) => (this.path, this.line) = (path, line);

            public void Apply()
            {
                Directory.CreateDirectory(Path.GetDirectoryName(path)!);
                var part = path + ".part";
                File.WriteAllText(part, line + "\n", new UTF8Encoding(false));
                File.Move(part, path, true);
            }

            public void Revert()
            {
                try { File.Delete(path); }
                catch (IOException) { /* a file that cannot be removed is overwritten by the next apply */ }
            }
        }

        // ---- a trial -------------------------------------------------------------------------------------------------

        public TrialResults Trial(IApplied mutant, IReadOnlyList<string> tests, IReadOnlyList<IReadOnlyList<string>> groups,
                                  long? boundMs, CancellationToken stop)
        {
            var asked = tests.Distinct(StringComparer.Ordinal).ToList();
            if (asked.Count == 0) return new TrialResults(Set(), Set(), Set(), Set());
            File.Delete(settings.ProgressFile);
            Directory.CreateDirectory(Path.GetDirectoryName(settings.ProgressFile)!);
            File.WriteAllText(settings.InstrumenterLog, "");

            var start = new ProcessStartInfo(settings.Run[0])
            {
                WorkingDirectory = settings.WorkingDirectory, RedirectStandardOutput = true, RedirectStandardError = true,
                RedirectStandardInput = true, UseShellExecute = false,
            };
            foreach (var argument in settings.Run.Skip(1)) start.ArgumentList.Add(argument);
            start.ArgumentList.Add("--filter");
            start.ArgumentList.Add(Filter(asked));

            using var log = new StreamWriter(settings.Log, false, new UTF8Encoding(false)) { AutoFlush = true };
            using var process = new Process { StartInfo = start };
            process.OutputDataReceived += (_, e) => { if (e.Data != null) lock (log) log.WriteLine(e.Data); };
            process.ErrorDataReceived += (_, e) => { if (e.Data != null) lock (log) log.WriteLine(e.Data); };
            process.Start();
            process.StandardInput.Close();
            process.BeginOutputReadLine();
            process.BeginErrorReadLine();

            // The bound is how long the tests may run, so it is counted from the first test's start and not from the
            // process's: starting a test host is not a test.
            Stopwatch? running = null;
            var begun = Stopwatch.StartNew();
            var killed = false;
            while (!process.WaitForExit(50))
            {
                if (running == null && Said(settings.ProgressFile).Any(l => l.StartsWith("start\t", StringComparison.Ordinal)))
                    running = Stopwatch.StartNew();
                var over = running != null ? boundMs != null && running.ElapsedMilliseconds > boundMs
                                           : begun.Elapsed > Startup(boundMs);
                if (over || stop.IsCancellationRequested)
                {
                    Kill(process);
                    killed = true;
                    break;
                }
            }
            process.WaitForExit(10_000);

            var started = new HashSet<string>(StringComparer.Ordinal);
            var ended = new HashSet<string>(StringComparer.Ordinal);
            var noticed = Set();
            var reached = Set();
            foreach (var line in Said(settings.ProgressFile))
            {
                var f = line.Split('\t');
                if (f[0] == "start" && f.Length == 2) started.Add(f[1]);
                else if (f[0] == "end" && f.Length == 4)
                {
                    ended.Add(f[1]);
                    if (f[2] == "failed") noticed.Add(f[1]);
                    if (f[3] == "1") reached.Add(f[1]);
                }
            }
            // A mutant the instrumenter could not put in is a run on the code as it was, and every test that passes it reads as
            // one that did not notice: said as what it is, and never as a survivor.
            var unapplied = Said(settings.InstrumenterLog).FirstOrDefault(l => l.StartsWith("unapplied\t", StringComparison.Ordinal));
            if (unapplied != null)
                throw new InvalidOperationException("the mutant could not be put into the compiled code: " + unapplied.Substring(10));
            if (!killed && started.Count == 0)
                throw new InvalidOperationException($"the test run began no test (exit {process.ExitCode}) — see {settings.Log}");
            var unfinished = Set(started.Where(t => !ended.Contains(t)));
            var unstarted = Set(asked.Where(t => !started.Contains(t)));
            return new TrialResults(noticed, unfinished, unstarted, reached);
        }

        /// <summary>How long a test host may take to begin its first test: generously, for it is a process, a build's output
        /// to read and a runner to start, and the bound is the tests' and not that.</summary>
        private static TimeSpan Startup(long? boundMs) => TimeSpan.FromMilliseconds(Math.Max(boundMs ?? 0, 300_000));

        private static void Kill(Process process)
        {
            try { process.Kill(true); }
            catch (Exception gone) when (gone is InvalidOperationException or System.ComponentModel.Win32Exception) { }
        }

        private static ISet<string> Set(IEnumerable<string>? from = null) =>
            new HashSet<string>(from ?? Array.Empty<string>(), StringComparer.Ordinal);

        private static string[] Said(string path)
        {
            try
            {
                using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
                using var reader = new StreamReader(stream, Encoding.UTF8);
                return reader.ReadToEnd().Split('\n', StringSplitOptions.RemoveEmptyEntries);
            }
            catch (IOException)
            {
                return Array.Empty<string>();
            }
        }

        /// <summary>A test filter that selects the asked tests: a theory's row is selected by its method, so every row runs
        /// and only the rows asked for are read.</summary>
        internal static string Filter(IEnumerable<string> tests) =>
            string.Join("|", tests.Select(t =>
            {
                var row = t.IndexOf('(');
                return "FullyQualifiedName=" + Escaped(row < 0 ? t : t.Substring(0, row));
            }).Distinct(StringComparer.Ordinal));

        private static string Escaped(string name)
        {
            var o = new StringBuilder();
            foreach (var c in name)
            {
                if ("\\()&|=!~".IndexOf(c) >= 0) o.Append('\\');
                o.Append(c);
            }
            return o.ToString();
        }
    }
}
