package org.plumbspec;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.BufferedReader;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.FileVisitResult;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.SimpleFileVisitor;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.Comparator;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.TreeMap;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

import javax.tools.JavaCompiler;
import javax.tools.JavaFileObject;
import javax.tools.SimpleJavaFileObject;
import javax.tools.ToolProvider;

/**
 * Java's mutation worker: the adapter's own parts, served over the mutation wire.
 *
 * <p>Run as {@code java -cp <adapter> org.plumbspec.MutationWorker <sources-root>[:<sources-root>...] <classpath>}: where the project's
 * production sources are, and the classpath its tests run on. It answers the core in {@link WireServer} and brings only what is Java's: the
 * sites a source file holds ({@link Mutants}), a mutant compiled by the JDK's own compiler, and the JVM that runs the citing
 * tests against it ({@link MutantRun}).
 *
 * <p><b>The project's source is never opened for writing.</b> A mutant is the file's text with one span replaced, compiled
 * from that text in memory into a directory of the worker's own, and that directory goes first on the classpath of the JVM that
 * runs the tests. So nothing a killed worker leaves behind can be a mutant standing in for the real class, there is no rescue
 * file to recover from, and a project's other processes never see a half-mutated tree. A mutant the compiler refuses is one the
 * project could not build, and no test is run against it ({@code dev07-2-3-sr06}).
 */
public final class MutationWorker implements WireServer.Handler {

    /** What a trial is allowed when nobody gave it a bound, as a Java mutation pass always allowed. */
    private static final long TIMEOUT_MILLIS = 120_000;

    private final List<Path> sources;
    private final String classpath;
    private Path root;

    MutationWorker(List<Path> sources, String classpath) {
        this.sources = sources;
        this.classpath = classpath;
    }

    public static void main(String[] args) throws IOException {
        if (args.length != 2) {
            System.err.println("usage: MutationWorker <sources-root>[:<sources-root>...] <classpath>");
            System.exit(2);
        }
        List<Path> sources = new ArrayList<Path>();
        for (String each : args[0].split(File.pathSeparator)) if (!each.isEmpty()) sources.add(Paths.get(each).toAbsolutePath());
        int status = WireServer.serveStdio(new MutationWorker(sources, args[1]));
        // END THE PROCESS: a test that left a non-daemon thread must not keep a worker alive that has been told to go.
        System.exit(status);
    }

    public String name() { return "plumb-java"; }

    public String language() { return "java"; }

    public List<String> instructions() { return Mutants.INSTRUCTIONS; }

    public void open(Path asked) throws IOException {
        root = asked.toRealPath();
    }

    public List<WireServer.Site> sites(List<String> scope) throws IOException {
        TreeMap<Path, Set<String>> located = new TreeMap<Path, Set<String>>();
        for (String member : scope) {
            Path file = locate(member);
            if (file == null) continue;
            if (!located.containsKey(file)) located.put(file, new LinkedHashSet<String>());
            located.get(file).add(member);
        }
        List<WireServer.Site> found = new ArrayList<WireServer.Site>();
        for (java.util.Map.Entry<Path, Set<String>> entry : located.entrySet()) {
            String name = relative(entry.getKey());
            for (Mutants.Found site : Mutants.describe(entry.getKey(), Text.read(entry.getKey()))) {
                if (!entry.getValue().contains(site.member)) continue;
                found.add(new WireServer.Site(site.kind, site.member, name, site.line, site.position, site.relation,
                        site.returned, site.binds));
            }
        }
        return found;
    }

    /** The source file a member is written in: its outermost class, under the sources root. Null where there is none. */
    private Path locate(String member) throws IOException {
        int hash = member.indexOf('#');
        String owner = hash < 0 ? member : member.substring(0, hash);
        int nested = owner.indexOf('$');
        String written = (nested < 0 ? owner : owner.substring(0, nested)).replace('.', File.separatorChar) + ".java";
        for (Path under : sources) {
            Path file = under.resolve(written);
            if (Files.isRegularFile(file)) return file.toRealPath();
        }
        return null;
    }

    private String relative(Path file) {
        return root.relativize(file).toString().replace(File.separatorChar, '/');
    }

    public WireServer.Applied prepare(WireServer.Mutation mutation) throws IOException {
        Path file = root.resolve(mutation.site.file).toRealPath();
        String source = Text.read(file);
        Mutants.Found site = null;
        for (Mutants.Found each : Mutants.describe(file, source)) {
            if (each.position == mutation.site.position && each.kind.equals(mutation.site.kind)
                    && each.member.equals(mutation.site.member) && each.line == mutation.site.line) site = each;
        }
        // A site the file no longer holds is a mutation made from a reading that has gone stale, and building something near
        // it would be a false result.
        if (site == null) throw new WireServer.Refused("the site is not in the file as it stands");
        String text;
        try {
            text = Mutants.render(source, site, new Mutants.Instruction(mutation.instruction, mutation.to));
        } catch (Mutants.Unfit unfit) {
            throw new WireServer.Refused(unfit.getMessage());
        }
        Path classes = Files.createTempDirectory("plumb-mutant-");
        if (!compiles(file, text, classes)) {
            delete(classes);
            return null;                                   // a mutant the project cannot build
        }
        return new Mutant(classes);
    }

    /** The mutated text, compiled from memory: nothing is written but the class files, into a directory that is the mutant's own. */
    private boolean compiles(Path file, final String text, Path into) throws IOException {
        JavaCompiler compiler = ToolProvider.getSystemJavaCompiler();
        if (compiler == null) throw new IOException("this runtime has no compiler; mutation needs a JDK");
        JavaFileObject unit = new SimpleJavaFileObject(file.toUri(), JavaFileObject.Kind.SOURCE) {
            @Override
            public CharSequence getCharContent(boolean ignoreEncodingErrors) { return text; }
        };
        // The adapter is on the compile path as well as the run path: a mutant carries a probe that says whether it was reached.
        List<String> options = Arrays.asList("-d", into.toString(), "-cp", classpath + File.pathSeparator + adapter(),
                "-proc:none", "-nowarn");
        try (javax.tools.StandardJavaFileManager files = compiler.getStandardFileManager(null, null, StandardCharsets.UTF_8)) {
            return compiler.getTask(null, files, new javax.tools.DiagnosticListener<JavaFileObject>() {
                public void report(javax.tools.Diagnostic<? extends JavaFileObject> diagnostic) { }
            }, options, null, Collections.singletonList(unit)).call();
        }
    }

    /** A compiled mutant: applying it is only saying so, and what makes it the class the tests see is where it goes on their classpath. */
    private final class Mutant implements WireServer.Applied {
        private final Path classes;

        Mutant(Path classes) { this.classes = classes; }

        public void apply() { }

        public void revert() { delete(classes); }
    }

    public WireServer.Results trial(WireServer.Applied mutant, List<String> tests, List<List<String>> groups, Long boundMs,
                                    AtomicBoolean stop) throws IOException {
        Set<String> asked = new LinkedHashSet<String>(tests);
        if (asked.isEmpty()) return WireServer.Results.none();
        Path classes = ((Mutant) mutant).classes;
        List<String> command = new ArrayList<String>(Arrays.asList(
                Paths.get(System.getProperty("java.home"), "bin", "java").toString(), "-ea", "-cp",
                classes + File.pathSeparator + classpath + File.pathSeparator + adapter(),
                "org.plumbspec.MutantRun"));
        ProcessBuilder builder = new ProcessBuilder(command).directory(root.toFile());
        builder.redirectError(ProcessBuilder.Redirect.INHERIT);
        final Process run = builder.start();

        final Set<String> started = new LinkedHashSet<String>(), over = new LinkedHashSet<String>(),
                noticed = new LinkedHashSet<String>(), reached = new LinkedHashSet<String>();
        Thread reading = new Thread(new Runnable() {
            public void run() {
                try (BufferedReader lines = new BufferedReader(new InputStreamReader(run.getInputStream(), StandardCharsets.UTF_8))) {
                    for (String line; (line = lines.readLine()) != null; ) {
                        synchronized (started) {
                            if (line.startsWith(MutantRun.STARTED)) started.add(line.substring(MutantRun.STARTED.length()));
                            else if (line.startsWith(MutantRun.FINISHED)) over.add(line.substring(MutantRun.FINISHED.length()));
                            else if (line.startsWith(MutantRun.NOTICED)) noticed.add(line.substring(MutantRun.NOTICED.length()));
                            else if (line.startsWith(MutantRun.REACHED)) reached.add(line.substring(MutantRun.REACHED.length()));
                        }
                    }
                } catch (IOException closed) {
                    // The process was taken down, and what it had said is what there is.
                }
            }
        }, "trial-reader");
        reading.setDaemon(true);
        reading.start();
        // The tests go in on standard input, so a long list never meets the limit of a command line.
        try (OutputStream in = run.getOutputStream()) {
            for (String test : asked) in.write((test + "\n").getBytes(StandardCharsets.UTF_8));
        } catch (IOException gone) {
            // It stopped before it was told what to run; what it reported is read all the same.
        }
        long deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(boundMs == null ? TIMEOUT_MILLIS : boundMs);
        try {
            while (!run.waitFor(50, TimeUnit.MILLISECONDS)) {
                if (stop.get() || System.nanoTime() > deadline) {
                    run.destroyForcibly();
                    run.waitFor();
                    break;
                }
            }
            reading.join(5000);
        } catch (InterruptedException interrupted) {
            run.destroyForcibly();
            Thread.currentThread().interrupt();
        }
        synchronized (started) {
            // A test that began and did not end is the one that hung: it is unfinished, and the tests behind it never began.
            Set<String> unfinished = new LinkedHashSet<String>(started);
            unfinished.removeAll(over);
            unfinished.removeAll(noticed);
            Set<String> unstarted = new LinkedHashSet<String>(asked);
            unstarted.removeAll(started);
            return new WireServer.Results(new LinkedHashSet<String>(noticed), unfinished, unstarted, new LinkedHashSet<String>(reached));
        }
    }

    /** Where this adapter's own classes are, so the JVM that runs the tests can find {@link MutantRun} and the probe. */
    private static String adapter() {
        try {
            return Paths.get(MutationWorker.class.getProtectionDomain().getCodeSource().getLocation().toURI()).toString();
        } catch (java.net.URISyntaxException | RuntimeException unknown) {
            return "";
        }
    }

    private static void delete(Path tree) {
        try {
            Files.walkFileTree(tree, new SimpleFileVisitor<Path>() {
                @Override
                public FileVisitResult visitFile(Path file, BasicFileAttributes attributes) throws IOException {
                    Files.deleteIfExists(file);
                    return FileVisitResult.CONTINUE;
                }

                @Override
                public FileVisitResult postVisitDirectory(Path directory, IOException failure) throws IOException {
                    Files.deleteIfExists(directory);
                    return FileVisitResult.CONTINUE;
                }
            });
        } catch (IOException left) {
            // A temporary directory that stays is only untidy; the worker's end sweeps what it can.
        }
    }
}
