package org.plumbspec;

import org.junit.platform.engine.TestExecutionResult;
import org.junit.platform.engine.discovery.DiscoverySelectors;
import org.junit.platform.launcher.TestIdentifier;
import org.junit.platform.launcher.TestExecutionListener;
import org.junit.platform.launcher.core.LauncherDiscoveryRequestBuilder;
import org.junit.platform.launcher.core.LauncherFactory;

import java.util.Arrays;

/**
 * Run tests against one mutant and say <em>which</em> of them noticed it (`dev07-2-3`).
 *
 * <p>Separate from {@link PlumbRunner} because it wants none of what that does. A mutant run needs
 * no manifest, no citations and no probe — every fact the full runner collects would be a fact
 * about broken code. This runs once per mutant, so what it does <em>not</em> do is the point.
 *
 * <p><b>Which tests, not whether any.</b> It used to answer with an exit code, which is one bit and
 * enough only while a mutant is compiled once per story. A mutant sitting in the scope of thirty
 * stories was compiled and run thirty times to learn the same thing about the same bytes, and the
 * only reason it had to be was that the answer could not be shared: *some test failed* cannot be
 * re-read as *this story's tests failed*. Naming the tests makes one run answer for every story
 * that scopes the mutant, and each story is still judged by its own citing tests and no others.
 *
 * <p>Usage: MutantRun &lt;unique-id&gt;...
 */
public final class MutantRun {

    /** Printed once per test that noticed. Read by {@link MutationWorker}; matched as a whole line. */
    static final String NOTICED = "plumb-noticed\t";

    /** Printed when nothing ran, so a broken selector cannot read as a surviving mutant. */
    static final String NOTHING_RAN = "plumb-nothing-ran";

    /** Printed once per test that actually EVALUATED the mutated expression (`dev07-2-4`).
     *
     *  <p>A test that never reaches a mutant cannot kill it, and saying so is what separates a
     *  gap in the tests from a mutant on a line the story's tests were never going to run. */
    static final String REACHED = "plumb-reached\t";

    /** Printed the moment a test begins, so a run that is cut short can say which test it was inside. */
    static final String STARTED = "plumb-started\t";

    /** Printed when a test is over, noticed or not: what is started and never finished is what hung. */
    static final String FINISHED = "plumb-finished\t";

    /**
     * The tests come as arguments, or one to a line on standard input when there are none (a long list outgrows a command
     * line). <b>In the order given, one at a time</b>, and each line is out the moment it is true: a hang is then the
     * last test that began, and the tests after it are the ones that never did. Handing the launcher the whole list at once
     * would let the engine choose the order and would leave nothing to say until the end, which is exactly when a hung
     * run has none to give.
     */
    public static void main(String[] args) throws java.io.IOException {
        java.util.List<String> ids = new java.util.ArrayList<>(Arrays.asList(args));
        if (ids.isEmpty()) {
            java.io.BufferedReader in = new java.io.BufferedReader(
                    new java.io.InputStreamReader(System.in, java.nio.charset.StandardCharsets.UTF_8));
            for (String line; (line = in.readLine()) != null; ) if (!line.isEmpty()) ids.add(line);
        }
        java.io.PrintStream out = new java.io.PrintStream(new java.io.FileOutputStream(java.io.FileDescriptor.out), true, "UTF-8");
        int[] started = {0};
        org.junit.platform.launcher.Launcher launcher = LauncherFactory.create();
        for (String id : ids) {
            boolean[] failed = {false};
            TestExecutionListener watching = new TestExecutionListener() {
                @Override
                public void executionStarted(TestIdentifier test) {
                    if (!test.isTest()) return;
                    started[0]++;
                    out.print(STARTED + id + "\n");
                    out.flush();
                    // Per test, not per run: the same mutant is faced by every citing test of every story that scoped it,
                    // and *which* of them reached it is the question.
                    PlumbFlag.clearHit();
                }

                @Override
                public void executionFinished(TestIdentifier test, TestExecutionResult result) {
                    // A test that FAILED noticed the mutant. Aborted is not noticing — an assumption that did not hold says
                    // nothing about whether the code changed underneath it.
                    if (!test.isTest()) return;
                    if (result.getStatus() == TestExecutionResult.Status.FAILED) failed[0] = true;
                }
            };
            launcher.execute(LauncherDiscoveryRequestBuilder.request()
                    .selectors(DiscoverySelectors.selectUniqueId(id)).build(), watching);
            if (failed[0]) out.print(NOTICED + id + "\n");
            if (PlumbFlag.wasHit()) out.print(REACHED + id + "\n");
            out.print(FINISHED + id + "\n");
            out.flush();
        }
        // A mutant nothing ran is not a mutant anything survived. Said rather than left to the reader of an empty list.
        if (started[0] == 0) out.println(NOTHING_RAN);
        out.flush();
        // END THE PROCESS. A suite that leaves a non-daemon executor running keeps the JVM alive after the last test, and
        // this one is waited on.
        System.exit(0);
    }
}
