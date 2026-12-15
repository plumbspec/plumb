import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.plumbspec.Proves;

/** One story's cases, one row each (`dev07-3-1-ur15`). JUnit names each row by its argument, and
 *  the adapter reads the case off that name, because a listener is never handed the argument. */
class CaseTest {

    @ParameterizedTest(name = "{0}")
    @ValueSource(strings = {"valid-two", "invalid-negative"})
    @Proves(value = "APP-6", depth = "wiring")
    void eachCaseDrivesTheEntryPoint(String kase) throws Exception {
        if (kase.startsWith("valid")) assert App.handleRequest(2) == 4;
        else assert App.handleRequest(-1) == -2;
    }
}
