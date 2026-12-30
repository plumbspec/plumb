using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Xml;
using Microsoft.VisualStudio.TestPlatform.ObjectModel;
using Microsoft.VisualStudio.TestPlatform.ObjectModel.DataCollection;
using Microsoft.VisualStudio.TestPlatform.ObjectModel.DataCollector.InProcDataCollector;
using Microsoft.VisualStudio.TestPlatform.ObjectModel.InProcDataCollector;

namespace PlumbSpec
{
    /// <summary>
    /// Watches a VSTest run from inside the testhost and turns it into facts (dev07-3-1) — never a
    /// verdict.
    /// </summary>
    /// <remarks>
    /// An in-process data collector, because it is the one seam every VSTest framework passes
    /// through: VSTest tells it each test's start and end on the thread the test runs on, whatever
    /// framework ran it. That is what lets one collector serve xUnit, NUnit and MSTest, as the JUnit
    /// Platform lets one listener serve every JVM engine. The launcher names it in the run settings,
    /// with where the run file and the manifest are, and nothing else configures it.
    /// </remarks>
    public sealed class Collector : InProcDataCollection
    {
        private const string NotChecked = "not-checked";

        private readonly Manifest manifest = new Manifest();

        /// <summary>Every test case this run saw, cited or not (dev07-3-2) — by VSTest's id, so
        /// each row of a theory is one.</summary>
        private readonly HashSet<Guid> seen = new HashSet<Guid>();

        /// <summary>Every test's grounding, cited or not, in the order they finished — what a reader
        /// needs when a board is not what they expected.</summary>
        private readonly List<(string Test, string Grounding)> groundingByTest =
            new List<(string, string)>();

        /// <summary>One reading of the clock for the whole run: every fact here was measured by one
        /// run, so facts from a single observation must not disagree about when they happened.</summary>
        private readonly string measuredAt =
            DateTime.UtcNow.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", CultureInfo.InvariantCulture);

        private string? manifestPath, runFile, instrumenterLog, trialProgress;

        /// <summary>The production members each test drove inside an entry point's window, by the test's
        /// name: what the mutation pass scopes a story's mutants by.</summary>
        private readonly List<(string Test, IReadOnlyList<string> Members)> drove =
            new List<(string, IReadOnlyList<string>)>();

        private bool entryPointsDeclared;

        /// <summary>How many tests the launcher found before the run, or none where it could not
        /// (dev07-1-5). The collector is never told a total by the runner, so this is what turns a
        /// count into a position.</summary>
        private int discovered;

        public void Initialize(IDataCollectionSink dataCollectionSink) { }

        public void TestSessionStart(TestSessionStartArgs testSessionStartArgs)
        {
            ReadConfiguration(testSessionStartArgs.Configuration);
            // The archetype is declared on the story, never on the test (dev07-4-2); the launcher
            // has already resolved it, so this keeps no copy and reads no config.
            foreach (var fact in RunFile.Read(runFile, "archetype"))
                if (fact.Length == 2) manifest.DeclareArchetype(fact[0], fact[1]);
            entryPointsDeclared = RunFile.Read(runFile, "entrypoint").Count > 0;
            var found = RunFile.Read(runFile, "discovered");
            if (found.Count > 0 && int.TryParse(found[0][0], out var total)) discovered = total;
            // The moment "not reported" becomes a real zero: from here an empty count means this
            // run looked and found nothing (dev07-3-2).
            manifest.ObservedTests = 0;
        }

        public void TestCaseStart(TestCaseStartArgs testCaseStartArgs)
        {
            var test = testCaseStartArgs.TestCase;
            if (test != null) Said("start\t" + NameOf(test));
        }

        public void TestCaseEnd(TestCaseEndArgs testCaseEndArgs)
        {
            var test = testCaseEndArgs.DataCollectionContext.TestCase;
            if (test == null) return;
            seen.Add(test.Id);
            manifest.ObservedTests = seen.Count;
            SayPosition();
            var name = NameOf(test);
            var result = Outcome(testCaseEndArgs.TestOutcome);
            var (type, method) = Citations.Split(test.FullyQualifiedName);
            var scope = Probe.Take(type + "." + method);
            var grounding = Grounding(scope);
            groundingByTest.Add((name, grounding));
            if (scope != null && scope.DroveAll().Count > 0) drove.Add((name, scope.DroveAll()));
            Said("end\t" + name + "\t" + result + "\t" + (scope != null && scope.Reach ? "1" : "0"));
            // The window's two facts, where a window was read; where it was not, not reported.
            var read = grounding != NotChecked ? scope : null;
            foreach (var claim in Citations.On(test.Source, test.FullyQualifiedName))
                manifest.Add(claim.Id, new Manifest.Citation(
                    name, claim.Depth, result, grounding, claim.Ref, claim.About, measuredAt,
                    read?.EnteredThroughAll(), read?.Outside, CaseOf(name)));
        }

        public void TestSessionEnd(TestSessionEndArgs testSessionEndArgs)
        {
            if (manifestPath == null) return;
            var version = RunFile.Read(runFile, "version");
            // After the run, as the JVM adapter records it: what made the measurements is only
            // known once they have been made (dev07-3-1).
            var reached = ReachedProduction();
            if (!reached) Settle();
            manifest.Observer = new Manifest.Provenance(
                "plumb-dotnet", version.Count == 0 ? "unreported" : version[0][0],
                RuntimeInformation.FrameworkDescription,
                reached
                    ? "IL probes, woven by the CLR Instrumentation Engine as the runtime compiled (production surface and entry points)"
                    : "none — citations only, grounding not observed");
            manifest.Write(manifestPath);
            Report();
            WriteDrove();
        }

        /// <summary>One line a test that drove production code under an entry point, and the members it drove, beside
        /// the manifest: the file the mutation pass reads to know where each story's tests reach.</summary>
        private void WriteDrove()
        {
            var o = new StringBuilder();
            foreach (var (test, members) in drove) o.Append(test).Append('\t').Append(string.Join(",", members)).Append('\n');
            File.WriteAllText(Path.Combine(Path.GetDirectoryName(manifestPath!)!, "wired.txt"), o.ToString(),
                              new UTF8Encoding(false));
            // `caller<TAB>callee`, one line a distinct pair, written on every run and empty when none was taken: present and
            // empty says "asked, nothing joined", which an absent file cannot (`dev07-1-3`).
            var joins = new StringBuilder();
            foreach (var (caller, callee) in Edges.Taken()) joins.Append(caller).Append('\t').Append(callee).Append('\n');
            File.WriteAllText(Path.Combine(Path.GetDirectoryName(manifestPath!)!, "edges.tsv"), joins.ToString(),
                              new UTF8Encoding(false));
        }

        /// <summary>One line of a trial's progress, where a mutation trial is watching: a test's start, and its end with
        /// its outcome and whether it reached the mutated instruction. Appended whole as it happens, because the run may
        /// be killed with a test still going and what it said is all there will be.</summary>
        private void Said(string line)
        {
            if (trialProgress == null) return;
            try
            {
                lock (drove) File.AppendAllText(trialProgress, line + "\n", new UTF8Encoding(false));
            }
            catch (IOException)
            {
                // A trial that cannot be watched reads as one that never began, and says so.
            }
        }

        /// <summary>
        /// What this run is entitled to say about the test that just ended (dev07-1-4), read from the
        /// window its own code opened.
        /// </summary>
        /// <remarks>
        /// An entry point reached while the test's window was open is <c>grounded</c>, by its own flow
        /// or by work it handed to another thread (dev07-1-4-ur9); a hand-off seen and not arrived is
        /// <c>dispatched</c>.
        /// No window is a test whose body never ran — skipped before it began, or marked by an
        /// attribute the weave does not know — and nothing could be asked of it. A test that ran
        /// nothing and was seen to read the artifact is <c>inert</c>; one that ran nothing and was
        /// seen to read nothing is <c>untouched</c>, which grants nothing, rather than <c>inert</c> on the
        /// strength of an absence.
        /// </remarks>
        private string Grounding(Probe.Scope? scope)
        {
            if (!entryPointsDeclared || scope == null) return NotChecked;
            // An arrival is the better fact and is checked first: the door was entered while the window
            // was open, on the test's own flow or on work it sent elsewhere (dev07-1-4-ur9). What is
            // left is a hand-off seen leaving, whose work may arrive after the window closed — not a
            // definite negative, because we stopped looking (dev07-1-4).
            if (scope.EnteredThrough().Count > 0 || scope.Elsewhere) return "grounded";
            if (scope.HandedOff) return "dispatched";
            if (scope.Ran) return "ungrounded";
            // `inert` is the positive claim that the artifact was read and none of it run, and it is made only for a read that
            // was seen (dev07-1-3-sr19): a test that touched nothing, or read it where the weave did not see, is `untouched`.
            return scope.Read ? "inert" : "untouched";
        }

        /// <summary>
        /// Whether the instrument met the project: the instrumenter says so of each production module
        /// as the runtime loads it, and nothing said is nothing woven, whatever was declared
        /// (dev07-1-3). Read once the run is over, because no test can know it while it finishes — a
        /// test that touches nothing may finish before any production module has loaded.
        /// </summary>
        private bool ReachedProduction()
        {
            if (instrumenterLog == null || !File.Exists(instrumenterLog)) return false;
            foreach (var line in File.ReadAllLines(instrumenterLog))
            {
                var fields = line.Split('\t');
                if (fields.Length >= 3 && fields[0] == "planned" && fields[2] == "production") return true;
            }
            return false;
        }

        /// <summary>
        /// With nothing woven, every fact read from an absence is withdrawn: <c>ungrounded</c> and
        /// <c>untouched</c> become <c>not-checked</c>, and the window facts go unreported. What a
        /// probe positively saw — <c>grounded</c>, <c>dispatched</c> — stands, though with no
        /// production probe it cannot have been seen.
        /// </summary>
        private void Settle()
        {
            static string Withdrawn(string grounding) =>
                grounding == "grounded" || grounding == "dispatched" ? grounding : NotChecked;
            manifest.Settle(c => Withdrawn(c.Grounding) == c.Grounding ? c
                : c with { Grounding = NotChecked, EnteredThrough = null, ReachedOutsideEntry = null });
            for (var i = 0; i < groundingByTest.Count; i++)
                groundingByTest[i] = (groundingByTest[i].Test, Withdrawn(groundingByTest[i].Grounding));
        }

        /// <summary>
        /// The runner's own word for what happened, untranslated (dev07-3-1). A skip is "specified,
        /// not built" in every framework VSTest runs.
        /// </summary>
        /// <remarks>
        /// <c>None</c> is NUnit's inconclusive — measured: MSTest's arrives as <c>Skipped</c> and
        /// NUnit's as <c>None</c>. Neither passed nor failed, so it reads as nothing observed either
        /// way, as MSTest's does; reading it as failed would claim evidence against that no test
        /// produced. <c>NotFound</c> is a test VSTest could not run at all, which is a break.
        /// </remarks>
        private static string Outcome(TestOutcome outcome) => outcome switch
        {
            TestOutcome.Passed => "passed",
            TestOutcome.Skipped => "skipped",
            TestOutcome.None => "skipped",
            _ => "failed",
        };

        /// <summary>
        /// The test, named so every row of a theory is its own. VSTest names each row of an xUnit
        /// theory or an MSTest data row by the same method, and puts the row only in the display
        /// name; NUnit puts it in the name itself. Keyed by the method alone, a failing row would
        /// hide behind a passing one.
        /// </summary>
        /// <summary>A case's name: a kind, a hyphen, and what it shows (dev07-3-1-sr4).</summary>
        private static readonly System.Text.RegularExpressions.Regex CaseName =
            new System.Text.RegularExpressions.Regex(
                @"(?<![\w-])(?:valid|invalid|corner)-[A-Za-z0-9][A-Za-z0-9_-]*");

        /// <summary>
        /// Which of the story's cases one row of a theory or data-driven test ran (dev07-3-1-sr4).
        /// VSTest hands a collector the row's name and never its arguments, so the case is read
        /// where the runner puts it: the first argument in the row named for a kind. A test with
        /// no row ran no case, whatever its method is called.
        /// </summary>
        internal static string? CaseOf(string name)
        {
            var row = name.IndexOf('(');
            if (row < 0) return null;
            var found = CaseName.Match(name.Substring(row));
            return found.Success ? found.Value : null;
        }

        internal static string NameOf(TestCase test)
        {
            var name = test.FullyQualifiedName;
            var display = test.DisplayName ?? "";
            var row = display.IndexOf('(');
            if (name.IndexOf('(') < 0 && row >= 0 && display.EndsWith(")", StringComparison.Ordinal))
                name += display.Substring(row);
            return name;
        }

        /// <summary>
        /// Where the run has got to, as <c>done discovered millis</c> beside the manifest
        /// (dev07-1-5) — the file the JVM runner and the Python adapter keep, so the launcher reads
        /// every adapter the one way. Rewritten rather than appended, so it is the current position
        /// and never a log; and never allowed to fail a run, because it is a courtesy.
        /// </summary>
        private void SayPosition()
        {
            if (manifestPath == null) return;
            try
            {
                var beside = Path.Combine(Path.GetDirectoryName(manifestPath) ?? ".", "progress.txt");
                File.WriteAllText(beside,
                    seen.Count + " " + discovered + " " + DateTimeOffset.UtcNow.ToUnixTimeMilliseconds());
            }
            catch (Exception)
            {
                // Progress is a courtesy. The run is the point.
            }
        }

        private void ReadConfiguration(string? configuration)
        {
            if (string.IsNullOrWhiteSpace(configuration)) return;
            var document = new XmlDocument();
            document.LoadXml(configuration);
            manifestPath = document.SelectSingleNode("//Manifest")?.InnerText;
            runFile = document.SelectSingleNode("//RunFile")?.InnerText;
            instrumenterLog = document.SelectSingleNode("//InstrumenterLog")?.InnerText;
            trialProgress = document.SelectSingleNode("//TrialProgress")?.InnerText;
        }

        /// <summary>
        /// What was observed about every test, beside the manifest, in the lines the JVM runner
        /// prints. A file rather than stdout, because the testhost's stdout is not the launcher's
        /// to read.
        /// </summary>
        private void Report()
        {
            var o = new StringBuilder();
            o.Append("grounded ").Append(groundingByTest.Count).Append(" test(s) -> ")
             .Append(manifestPath).Append('\n');
            foreach (var (test, grounding) in groundingByTest)
                o.Append("   ").Append(grounding.PadRight(11)).Append(' ').Append(test).Append('\n');
            // Nothing cited anything: a real answer, said, because a silent empty manifest is how a
            // broken adapter looks like a spec with no work in it.
            if (manifest.IsEmpty)
                o.Append("plumb: no [Proves] citations found — nothing to derive a board from\n");
            File.WriteAllText(Path.Combine(Path.GetDirectoryName(manifestPath!)!, "report.txt"),
                              o.ToString(), new UTF8Encoding(false));
        }
    }
}
