import org.junit.jupiter.api.Test;
import org.plumbspec.Proves;

/** Three tests, three different truths about how they reached the system. */
class GroundingTest {

    @Test
    @Proves(value = "APP-1", depth = "wiring")
    void drivesTheEntryPointDirectly() throws Exception {
        assert App.handleRequest(2) == 4;
    }

    @Test
    @Proves(value = "APP-2", depth = "wiring")
    void handsTheEntryPointToAPoolThatAlreadyExisted() throws Exception {
        // The case a thread-local flag cannot survive, and the reason this is observed from
        // outside the process rather than propagated inside it.
        assert App.POOL.submit(() -> App.handleRequest(2)).get() == 4;
    }

    @Test
    @Proves(value = "APP-8", depth = "wiring")
    void handsOffWorkThatReachesNothing() throws Exception {
        // Work leaves for a thread this run is not following and arrives at no entry point. That is
        // what `dispatched` is for: the hand-off was seen and nothing was seen to come of it, so the
        // answer is neither `grounded` nor the definite negative `ungrounded`.
        assert App.POOL.submit(() -> 1).get() == 1;
    }

    @Test
    @Proves(value = "APP-9", depth = "wiring")
    void startsAProcessThatTakesTheEntryPoint() throws Exception {
        // A process hand-off is an entry point, not an absence (`dev07-1-4-ur9`): the child enters
        // the door in a JVM of its own, and the door is this test's all the same.
        String java = System.getProperty("java.home") + "/bin/java";
        Process child = new ProcessBuilder(java, "-cp", System.getProperty("java.class.path"), "App", "2")
                .redirectErrorStream(true).start();
        while (child.getInputStream().read() >= 0) { }
        assert child.waitFor() == 0;
    }

    @Test
    @Proves(value = "APP-5", depth = "wiring")
    void drivesTheEntryPointWithoutCheckingIt() throws Exception {
        // Grounds exactly as APP-1 does and would not notice the answer changing. Grounding
        // cannot tell the two apart; mutation is the only thing here that can.
        App.handleRequest(2);
    }

    @Test
    @Proves(value = "APP-7", depth = "wiring")
    void goesOnPastTheEntryPointAfterItHasReturned() {
        // Grounds as APP-1 does, and then runs production no entry point reaches — after the door
        // has closed, so the window being open at the time is not what puts it inside. The board
        // says so (`grounding.reached-outside`) rather than letting one call vouch for both.
        assert App.handleRequest(2) == 4;
        assert App.orphan(2) == 3;
    }

    @Test
    void closesTheWindowWhenTheEntryPointThrows() {
        // Cites nothing on purpose: what it demonstrates is a property of the instrument, not of a
        // story, and a citation here would put the instrument's own behaviour on the board.
        //
        // Drives an entry point that throws, then — in the same test, on the same thread — drives
        // production code that no entry point reaches. If the window closed on the exception path,
        // `orphan` is outside it and chapter 4 will not scope a mutant to it. If it did not, the
        // window is still open, `orphan` is recorded as though the entry point had reached it, and
        // every later call on this thread joins it.
        try {
            App.failingRequest(2);
            assert false : "the entry point was supposed to throw";
        } catch (IllegalStateException expected) {
            // The path being tested.
        }
        assert App.orphan(2) == 3;
    }

    @Test
    @Proves(value = "APP-3", depth = "unit")
    void exercisesCodeNoEntryPointReaches() {
        assert App.orphan(2) == 3;
    }
}
