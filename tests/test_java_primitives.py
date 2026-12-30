"""The primitives the Java worker is built from, each held alone (``dev07-2-3``).

The wire's own suite (``test_mutation_wire_conformance``) holds the worker as a whole, from the outside. These hold the two
pieces it is made of that have a behaviour worth saying alone: the JSON the wire is spoken in, and the description of a
source file's sites with the rendering of an instruction at one. Each is compiled into a harness of its own and driven from
here, in the package of the class it holds, because both are the adapter's and not its callers'.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
ADAPTER = REPO / "adapters" / "java" / "adapter" / "target" / "classes"

needs_adapter = pytest.mark.skipif(
    shutil.which("javac") is None or not ADAPTER.is_dir(),
    reason="needs a JDK and `mvn -f adapters/java/pom.xml package` to have run")


def _run(tmp_path, name: str, source: str, stdin: str = "", *args, told: str | None = None) -> str:
    work = tmp_path / name
    (work / "org" / "plumbspec").mkdir(parents=True)
    (work / "org" / "plumbspec" / f"{name}.java").write_text(source)
    built = subprocess.run(["javac", "-cp", str(ADAPTER), "-d", str(work), str(work / "org" / "plumbspec" / f"{name}.java")],
                           capture_output=True, text=True)
    assert built.returncode == 0, built.stderr
    # Not what a window lent this process: a board runs these tests with its own window open, and a
    # harness that inherited the drop would read as though a window were open in it (`dev07-1-4-sr7`).
    clean = {k: v for k, v in os.environ.items() if k not in ("PLUMB_DOORS_DROP", "JAVA_TOOL_OPTIONS")}
    if told is not None:
        clean["PLUMB_DOORS_DROP"] = told
    ran = subprocess.run(["java", "-cp", f"{work}{os.pathsep}{ADAPTER}", f"org.plumbspec.{name}", *args],
                         input=stdin, capture_output=True, text=True, encoding="utf-8", env=clean)
    assert ran.returncode == 0, ran.stderr
    return ran.stdout


# ---- JSON, against the language's own -------------------------------------------------------------------------------------

_JSON = '''package org.plumbspec;
import java.io.*;
public class JsonCheck {
    public static void main(String[] a) throws Exception {
        BufferedReader in = new BufferedReader(new InputStreamReader(System.in, "UTF-8"));
        PrintStream out = new PrintStream(System.out, true, "UTF-8");
        for (String line; (line = in.readLine()) != null; ) {
            String text = line;
            try { out.println("OK " + Json.write(Json.parse(text))); }
            catch (Json.Malformed bad) { out.println("MALFORMED"); }
        }
    }
}
'''

VALID = ['{}', '[]', '0', '-7', '9007199254740993', 'true', 'false', 'null', '"a"', '"\\u00e9\\u2028\\"\\\\/\\b\\f\\n\\r\\t"',
         ' [1 , 2 ] ', '{"a":[1,-2,{"b":null,"c":true}],"d":"x"}', '{"a":1,"a":2}', '"é€😀"', '[[[[[]]]]]']
INVALID = ['', '{', '[1,]', '{"a" 1}', '{1:2}', 'tru', '"abc', '[1 2]', '{"a":1}x', "'a'", '"\\x"', '"\\u12"', '"\\uzzzz"',
           '[' * 300, '{"a":}', '-', '--1', '1.2.3', '"a\tb"']


@needs_adapter
@pytest.mark.proves("dev07-2-3", depth="unit")
def test_json_reads_what_the_language_reads_and_writes_what_it_reads_back(tmp_path):
    said = _run(tmp_path, "JsonCheck", _JSON, "\n".join([*VALID, *INVALID]) + "\n").splitlines()
    assert len(said) == len(VALID) + len(INVALID)
    for text, answer in zip(VALID, said):
        assert answer.startswith("OK "), f"{text!r} is JSON and was refused"
        written = answer[3:]
        assert json.loads(written) == json.loads(text), f"{text!r} came back as {written!r}"
        assert "\n" not in written and "\u2028" not in written and "\u2029" not in written, "one message is one line"
    for text, answer in zip(INVALID, said[len(VALID):]):
        assert answer == "MALFORMED", f"{text!r} is not JSON and was read as {answer!r}"


# ---- sites and instructions -----------------------------------------------------------------------------------------------

_SITES = '''package org.plumbspec;
import java.nio.file.*;
import java.util.*;
public class SitesCheck {
    public static void main(String[] a) throws Exception {
        Path file = Paths.get(a[0]);
        String source = Text.read(file);
        List<Mutants.Found> found = Mutants.describe(file, source);
        for (Mutants.Found f : found)
            System.out.println("SITE " + f.position + " " + f.kind + " " + f.member + " " + f.line + " " + f.relation + " "
                + f.returned + " " + f.binds);
        for (int i = 1; i + 1 < a.length; i += 2) {
            Mutants.Found site = found.get(Integer.parseInt(a[i]));
            String[] how = a[i + 1].split(":", -1);
            try {
                System.out.println("RENDER " + a[i] + " " + Mutants.render(source, site,
                    new Mutants.Instruction(how[0], how.length > 1 && !how[1].isEmpty() ? how[1] : null)).replace("\\n", "\\\\n"));
            } catch (Mutants.Unfit unfit) {
                System.out.println("UNFIT " + a[i] + " " + unfit.getMessage());
            }
        }
    }
}
'''

_SOURCE = '''package shop;

class Shop {
    private int count;
    static final int LIMIT = 3;
    boolean over(int n) {
        if (n > 5 && n != LIMIT) {
            return true;
        }
        return false;
    }
    int next(int n) {
        return n + 1;
    }
    String label(int n) {
        if (n == 0) return null;
        return "n" + n;
    }
    static class Inner {
        long twice(long n) { return n * 2; }
    }
    void note() { count++; }
}
'''


def _sites(tmp_path, *instructions):
    target = tmp_path / "Shop.java"
    target.write_text(_SOURCE)
    said = _run(tmp_path, "SitesCheck", _SITES, "", str(target), *instructions).splitlines()
    sites = [line.split() for line in said if line.startswith("SITE ")]
    rendered = {int(line.split()[1]): line.split(" ", 2)[2] for line in said if line.startswith("RENDER ")}
    unfit = {int(line.split()[1]): line.split(" ", 2)[2] for line in said if line.startswith("UNFIT ")}
    return sites, rendered, unfit


@needs_adapter
@pytest.mark.proves("dev07-2-3", depth="unit")
def test_every_site_of_a_file_is_numbered_by_its_place_in_the_file_and_in_the_order_the_tree_is_walked(tmp_path):
    sites, _, _ = _sites(tmp_path)
    assert [(s[1], s[2], s[3], s[4]) for s in sites] == [
        ("0", "branch", "shop.Shop#over", "7"),
        ("1", "comparison", "shop.Shop#over", "7"),      # an `if` is met before the comparisons inside its condition
        ("2", "comparison", "shop.Shop#over", "7"),
        ("3", "return", "shop.Shop#over", "8"),
        ("4", "return", "shop.Shop#over", "10"),
        ("5", "return", "shop.Shop#next", "13"),
        ("6", "branch", "shop.Shop#label", "16"),
        ("7", "comparison", "shop.Shop#label", "16"),
        ("8", "return", "shop.Shop#label", "17"),
        ("9", "return", "shop.Shop$Inner#twice", "20"),
    ], "the numbering belongs to the file, whatever scope is asked about; a nested class is named as the JVM names it"
    assert not [s for s in sites if s[2] == "return" and s[4] == "16"], "`return null` for `null` is not a site: no test can notice it"
    assert not [s for s in sites if s[3].endswith("#note")], "`count++` holds nothing a rule changes"


@needs_adapter
@pytest.mark.proves("dev07-2-3", depth="unit")
def test_a_site_says_what_it_is_so_that_an_instruction_can_be_chosen_without_reading_the_tree_again(tmp_path):
    sites, _, _ = _sites(tmp_path)
    by = {int(s[1]): s for s in sites}
    assert (by[1][5], by[2][5]) == (">", "!="), "a comparison names the relation it holds"
    assert [by[i][6] for i in (3, 4, 5, 8, 9)] == ["boolean", "boolean", "numeric", "other", "numeric"], \
        "a return is read off the method's declared type"
    assert all(s[7] == "false" for s in sites), "nothing here binds a pattern"


@needs_adapter
@pytest.mark.proves("dev07-2-3", depth="unit")
def test_an_instruction_is_rendered_at_the_site_it_names_and_nowhere_else(tmp_path):
    _, rendered, unfit = _sites(tmp_path, "1", "replace_relation:<=", "2", "replace_relation:==", "3", "negate_value", "5", "next_value", "8", "no_value",
                                "0", "negate_condition")
    assert "n <= 5" in rendered[1] and "n != LIMIT" in rendered[1], "one comparison changes, its neighbour does not"
    assert "PlumbFlag.hit(n == LIMIT)" in rendered[2], "a relation of two characters is replaced whole"
    assert "!(true)" in rendered[3] and "return false;" in rendered[3]
    assert "(int)((n + 1) + 1)" in rendered[5], "a numeric return is cast back to the type it was declared to return"
    assert "PlumbFlag.hit(null)" in rendered[8]
    assert "!(n > 5 && n != LIMIT)" in rendered[0]
    assert all("org.plumbspec.PlumbFlag.hit(" in text for text in rendered.values()), "each mutant says whether it was reached"
    assert not unfit


@needs_adapter
@pytest.mark.proves("dev07-2-3", depth="unit")
def test_an_instruction_a_site_cannot_take_is_refused_and_never_built_anyway(tmp_path):
    _, rendered, unfit = _sites(tmp_path, "3", "replace_relation:<=", "1", "negate_value", "0", "next_value", "1", "replace_relation:in",
                                "3", "teleport", "9", "no_value")
    assert set(unfit) == {3, 1, 0}, "a relation on a return, a value on a comparison, a value on a branch: each is for another site"
    assert "Java has no relation in" in unfit[1], "a relation Java cannot write is said so, by name"
    assert 9 in rendered, "an instruction a site can take is not refused for what its neighbours were asked"


# ---- the server, held without a worker behind it --------------------------------------------------------------------------

_SERVER = '''package org.plumbspec;
import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.atomic.AtomicBoolean;
public class ServerCheck {
    static Set<String> set(String... names) { return new LinkedHashSet<String>(Arrays.asList(names)); }
    public static void main(String[] a) throws Exception {
        WireServer.Handler careless = new WireServer.Handler() {
            public String name() { return "careless"; }
            public String language() { return "none"; }
            public List<String> instructions() { return Arrays.asList("negate_condition"); }
            public void open(Path root) { }
            public List<WireServer.Site> sites(List<String> scope) { return new ArrayList<WireServer.Site>(); }
            public WireServer.Applied prepare(WireServer.Mutation mutation) {
                return new WireServer.Applied() { public void apply() { } public void revert() { } };
            }
            public WireServer.Results trial(WireServer.Applied mutant, List<String> tests, List<List<String>> groups, Long bound,
                                            AtomicBoolean stop) {
                // Names nobody asked about, in an order nobody asked for: what a handler that is not careful might say.
                return new WireServer.Results(set("z", "b", "a"), set("a"), set(), set("b", "y"));
            }
        };
        new WireServer(careless, System.in, new PrintStream(System.out, true, "UTF-8")).serve();
    }
}
'''


@needs_adapter
@pytest.mark.proves("dev07-2-3", depth="unit")
def test_what_a_handler_reports_is_drawn_from_what_was_asked_in_the_order_it_was_asked_and_only_once(tmp_path):
    (tmp_path / "x.txt").write_text("x")
    site = {"kind": "branch", "member": "m", "file": "x.txt", "line": 1, "position": 0}
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocol": 1, "root": str(tmp_path)}},
        {"jsonrpc": "2.0", "id": 2, "method": "mutant.prepare",
         "params": {"mutation": {"id": "x", "operator": "negate-branch", "site": site, "instruction": {"type": "negate_condition"}}}},
        {"jsonrpc": "2.0", "id": 3, "method": "mutant.apply", "params": {"mutant": "m1"}},
        {"jsonrpc": "2.0", "id": 4, "method": "mutant.trial", "params": {"mutant": "m1", "tests": ["a", "b", "a"]}},
    ]
    said = [json.loads(line) for line in
            _run(tmp_path, "ServerCheck", _SERVER, "".join(json.dumps(r) + "\n" for r in requests)).splitlines()]
    trial = next(message for message in said if message["id"] == 4)["result"]
    assert trial == {"noticed": ["a", "b"], "unfinished": ["a"], "unstarted": [], "reached": ["b"]}


# ---- the window's two facts -----------------------------------------------------------------------------------------------

_WINDOW = '''package org.plumbspec;
import java.util.*;
public class WindowCheck {
    static void say(String what) {
        System.out.println(what + " " + PlumbFlag.throughAll() + " " + PlumbFlag.outsideEntry());
    }
    public static void main(String[] a) throws Exception {
        PlumbFlag.doors = true;

        PlumbFlag.reset(); PlumbFlag.entered("A"); PlumbFlag.entered("B"); PlumbFlag.touched();
        PlumbFlag.left(); PlumbFlag.left(); say("nested");

        PlumbFlag.reset(); PlumbFlag.entered("B"); PlumbFlag.left();
        PlumbFlag.entered("A"); PlumbFlag.left(); PlumbFlag.entered("B"); PlumbFlag.left(); say("each-once-in-order");

        PlumbFlag.reset(); PlumbFlag.entered("A"); PlumbFlag.touched(); PlumbFlag.left(); say("inside");
        PlumbFlag.touched(); say("after-it-closed");

        PlumbFlag.reset(); PlumbFlag.touched(); say("no-door");

        PlumbFlag.reset(); PlumbFlag.carried(); PlumbFlag.touched(); PlumbFlag.entered("A");
        PlumbFlag.left(); PlumbFlag.released(); say("carried");

        PlumbFlag.reset(); PlumbFlag.entered("A"); PlumbFlag.wired("S#m"); PlumbFlag.left();
        PlumbFlag.wired("S#n"); say("wired");

        PlumbFlag.reset(); PlumbFlag.entered("A");
        final Thread started = new Thread(new Runnable() { public void run() { PlumbFlag.touched(); } });
        PlumbFlag.handoffTo(started); started.start(); started.join(); PlumbFlag.left(); say("started-inside");

        PlumbFlag.reset(); final Thread stray = new Thread(new Runnable() { public void run() { PlumbFlag.touched(); } });
        stray.start(); stray.join(); say("started-outside");

        PlumbFlag.reset(); PlumbFlag.entered("A"); PlumbFlag.left(); PlumbFlag.touched(); PlumbFlag.reset(); say("reset");

        PlumbFlag.doors = false;
        PlumbFlag.reset(); say("bare-nothing-ran");
        PlumbFlag.ran = true; say("bare-ran");
    }
}
'''


@needs_adapter
@pytest.mark.proves("dev07-1-4", depth="unit")
def test_the_window_names_the_outermost_doors_and_says_when_production_ran_outside_them(tmp_path):
    """`ur3` and `ur4` held at the primitive, apart from any weave (`dev07-1-4`).

    One door is named when it is the first on a thread's own stack, however many are opened inside
    it, so declaring another door never rewrites the fact for a test that did not change. A window
    carried here from the thread that sent the work does not hide the door the work came in
    through. Production run once the door has returned is outside it; production run on a thread
    the window started is inside. Where no door is declared there is no window to be outside of,
    and the answer is only whether production ran.
    """
    said = {line.split(" ", 1)[0]: line.split(" ", 1)[1]
            for line in _run(tmp_path, "WindowCheck", _WINDOW).splitlines()}
    assert said == {
        "nested": "[A] false",
        "each-once-in-order": "[B, A] false",
        "inside": "[A] false",
        "after-it-closed": "[A] true",
        "no-door": "[] true",
        "carried": "[A] false",
        "wired": "[A] true",
        "started-inside": "[A] false",
        "started-outside": "[] true",
        "reset": "[] false",
        "bare-nothing-ran": "[] false",
        "bare-ran": "[] true",
    }


_WITHHELD = '''package org.plumbspec;
import java.util.*;
public class WithheldCheck {
    public static void main(String[] a) {
        Manifest m = new Manifest();
        m.add("S-1", new Manifest.Citation("t1", "unit", "passed", "grounded", null, null, "now", null,
                Arrays.asList("A#door"), Boolean.TRUE));
        m.add("S-1", new Manifest.Citation("t2", "unit", "passed", "ungrounded", null, null, "now", null,
                Arrays.asList("A#door"), Boolean.TRUE));
        Map<String, String> unobserved = new HashMap<String, String>();
        unobserved.put("t1", "not-checked");
        m.ground(unobserved);
        for (String line : m.toJson().split("\\n"))
            if (line.contains("\\"test\\"")) System.out.println(line.trim());
    }
}
'''


@needs_adapter
@pytest.mark.proves("dev07-1-4", depth="unit")
def test_the_window_facts_are_withheld_for_a_test_nothing_was_watching_and_kept_for_the_rest(tmp_path):
    """Where the agent reached none of the project nothing was observed, so neither fact is
    claimed (`dev07-1-4-ur3`, `ur4`): a missing observation is not an empty one. A test the run
    did watch keeps what it recorded, and the document says so in the two keys the contract names.
    """
    said = _run(tmp_path, "WithheldCheck", _WITHHELD).splitlines()
    withheld = next(line for line in said if '"test": "t1"' in line)
    kept = next(line for line in said if '"test": "t2"' in line)
    assert '"grounding": "not-checked"' in withheld
    assert '"entered_through": null, "reached_outside_entry": null' in withheld
    assert '"entered_through": ["A#door"], "reached_outside_entry": true' in kept


_NAMED = '''package org.plumbspec;
import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.*;
public class NamedCheck {
    public static void main(String[] a) {
        // A constructor cannot be wrapped, so its entry advice is the prologue and not the wrapper.
        Pointcut where = new Pointcut(Arrays.asList("App"), Arrays.<String>asList(),
                Arrays.asList("App#<init>"), false, false);
        Advice advice = where.entering("App", "<init>");
        Constants pool = new Constants(10);
        advice.emit(new ByteArrayOutputStream(), pool);
        System.out.println(new String(pool.appended(), StandardCharsets.ISO_8859_1).contains("App#<init>"));
    }
}
'''


@needs_adapter
@pytest.mark.proves("dev07-1-4", depth="unit")
def test_an_entry_point_that_cannot_be_wrapped_still_names_itself_when_it_is_entered(tmp_path):
    """The wrapper carries the name for an entry point it can wrap; a declared constructor cannot
    be, and its prologue has to say which door it is (`dev07-1-4-ur3`)."""
    assert _run(tmp_path, "NamedCheck", _NAMED).strip() == "true"


_CHILDREN = '''package org.plumbspec;
import java.io.*;
import java.util.*;
public class ChildrenCheck {
    static String say(ProcessBuilder b) {
        Map<String, String> e = b.environment();
        return e.get("PLUMB_DOORS_DROP") + " | " + e.get("JAVA_TOOL_OPTIONS");
    }
    static void append(String file, String line) throws Exception {
        FileWriter w = new FileWriter(file, true);
        w.write(line + "\\n");
        w.close();
    }
    public static void main(String[] a) throws Exception {
        PlumbFlag.childAgent = "-javaagent:/x/agent.jar=p|t|A#door";
        ProcessBuilder shut = new ProcessBuilder("true");
        PlumbFlag.lend(shut);
        System.out.println("shut " + shut.environment().containsKey("PLUMB_DOORS_DROP"));

        PlumbFlag.reset();
        PlumbFlag.openWindow();
        ProcessBuilder open = new ProcessBuilder("true");
        open.environment().put("JAVA_TOOL_OPTIONS", "-Xmx64m");
        PlumbFlag.lend(open);
        PlumbFlag.lend(open);
        String drop = open.environment().get("PLUMB_DOORS_DROP");
        System.out.println("open " + (drop != null && new File(drop).isFile()));
        System.out.println("option " + open.environment().get("JAVA_TOOL_OPTIONS"));

        append(drop, "B#door");
        append(drop, "A#door");
        append(drop, "B#door");
        PlumbFlag.closeWindow();
        System.out.println("through " + PlumbFlag.throughAll());
        System.out.println("anywhere " + PlumbFlag.enteredAnywhere());
        System.out.println("outside " + PlumbFlag.outsideEntry());
        System.out.println("gone " + !new File(drop).exists());

        append(drop, "Z#late");
        System.out.println("late " + PlumbFlag.throughAll());
        PlumbFlag.reset();
        System.out.println("reset " + PlumbFlag.throughAll() + " " + PlumbFlag.enteredAnywhere());
    }
}
'''


@needs_adapter
@pytest.mark.proves("dev07-1-4", depth="unit")
def test_a_process_is_lent_the_window_and_what_it_entered_is_read_as_the_window_closes(tmp_path):
    """`ur9` and `sr7` held at the primitive, apart from any weave (`dev07-1-4`).

    A process started while a window is open is told where to put the doors it enters, and which
    agent to carry; one started with no window open is told nothing. What it wrote is read when the
    window closes, each door once and in the order first named, and counts as an entry through a door
    though no thread of this process entered one. A process that writes after the window closed is
    credited to nobody, and the next window starts clean.
    """
    said = {line.split(" ", 1)[0]: line.split(" ", 1)[1]
            for line in _run(tmp_path, "ChildrenCheck", _CHILDREN).splitlines()}
    assert said["shut"] == "false"
    assert said["open"] == "true"
    assert said["option"] == "-Xmx64m -javaagent:/x/agent.jar=p|t|A#door", "lent once, after what was there"
    assert said["through"] == "[B#door, A#door]"
    assert said["anywhere"] == "true"
    assert said["outside"] == "false"
    assert said["gone"] == "true"
    assert said["late"] == "[B#door, A#door]"
    assert said["reset"] == "[] false"


_TELLS = '''package org.plumbspec;
public class TellsCheck {
    public static void main(String[] a) {
        PlumbFlag.entered("B#door");
        PlumbFlag.entered("A#door");
        PlumbFlag.entered("B#door");
    }
}
'''


@needs_adapter
@pytest.mark.proves("dev07-1-4", depth="unit")
def test_a_process_names_each_door_once_while_the_window_is_open_and_writes_nowhere_after(tmp_path):
    """The other side of `sr7`: a process told where to put its doors does it once for each, and only
    for as long as the file it was told about is there.

    The opener removes the file as the window closes, so a process that ends after the window finds
    nothing to write to and credits nobody. Creating it again would put a door into a window that is
    shut, and the next test to open one at the same place would be credited with it.
    """
    open_window = tmp_path / "drop.txt"
    open_window.write_text("")
    _run(tmp_path, "TellsCheck", _TELLS, told=str(open_window))
    assert open_window.read_text().splitlines() == ["B#door", "A#door"]

    shut = tmp_path / "gone.txt"
    (tmp_path / "after").mkdir()
    _run(tmp_path / "after", "TellsCheck", _TELLS, told=str(shut))
    assert not shut.exists(), "a process that ends after the window wrote where nobody was reading"
