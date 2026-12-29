package org.plumbspec;

import java.io.BufferedReader;
import java.io.FileDescriptor;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.InvalidPathException;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * A worker's side of the mutation wire, for a language written in Java: everything but the language.
 *
 * <p>The protocol and nothing of any language, as {@code plumb.mutationserve} is for one written in Python, and held to the
 * same suite (``tests/wire_conformance.py``): it reads and answers a line at a time, refuses what is malformed by the code the
 * suite names, keeps the table of mutants and the rule that one is applied at a time, answers each request once, stops a trial
 * when it is cancelled, and puts the project back when it is told to shut down or its input closes.
 *
 * <p>What it is handed is a {@link Handler}: what only the language knows. It is given values and returns values and never reads
 * or writes a line of JSON. A request is read on one thread so a {@code cancel} is seen while a trial runs; everything else
 * waits its turn on another.
 */
final class WireServer {

    static final long PROTOCOL = 1;
    static final long PARSE_ERROR = -32700, INVALID_REQUEST = -32600, NO_SUCH_METHOD = -32601, INVALID_PARAMS = -32602,
            INTERNAL_ERROR = -32603, NOT_INITIALIZED = -32002, CANCELLED = -32800;

    /** How long a worker waits for its executor to finish what it was given when its input closes. */
    private static final long DRAIN_SECONDS = 30;

    /** A request a handler will not serve, with the code the wire names for it (usually invalid params). */
    static final class Refused extends RuntimeException {
        final long code;

        Refused(String message) { this(message, INVALID_PARAMS); }

        Refused(String message, long code) { super(message); this.code = code; }
    }

    /** A site as the wire spells it. */
    static final class Site {
        final String kind, member, file, relation, returned;
        final long line, position;
        final boolean binds;

        Site(String kind, String member, String file, long line, long position, String relation, String returned,
             boolean binds) {
            this.kind = kind; this.member = member; this.file = file; this.line = line; this.position = position;
            this.relation = relation; this.returned = returned; this.binds = binds;
        }

        Map<String, Object> toWire() {
            Map<String, Object> written = new LinkedHashMap<String, Object>();
            written.put("kind", kind);
            written.put("member", member);
            written.put("file", file);
            written.put("line", line);
            written.put("position", position);
            if (relation != null) written.put("relation", relation);
            if (returned != null) written.put("returned", returned);
            if (binds) written.put("binds", Boolean.TRUE);
            return written;
        }
    }

    /** What a client asked a worker to change, and how. */
    static final class Mutation {
        final String operator, instruction, to;
        final Site site;

        Mutation(String operator, Site site, String instruction, String to) {
            this.operator = operator; this.site = site; this.instruction = instruction; this.to = to;
        }
    }

    /** What a trial reported. {@code reached} is null where the worker does not say. */
    static final class Results {
        final Set<String> noticed, unfinished, unstarted, reached;

        Results(Set<String> noticed, Set<String> unfinished, Set<String> unstarted, Set<String> reached) {
            this.noticed = noticed; this.unfinished = unfinished; this.unstarted = unstarted; this.reached = reached;
        }

        static Results none() {
            return new Results(new LinkedHashSet<String>(), new LinkedHashSet<String>(), new LinkedHashSet<String>(), null);
        }
    }

    /** A mutant that can be put where the tests will find it, and taken away again. */
    interface Applied {
        void apply() throws IOException;

        /** Always safe, and the end of it: what is not applied has nothing to put back, and what is gone has nothing to say. */
        void revert();
    }

    /** What only the language knows. */
    interface Handler {
        String name();

        String language();

        /** The wire names of the instructions it can render. */
        List<String> instructions();

        /** Told where the project is, once. Refuse a folder it cannot work in. */
        void open(Path root) throws IOException;

        /** The sites of these members, each numbered by its file and never by what was asked about. */
        List<Site> sites(List<String> scope) throws IOException;

        /** The mutant, or null where the project cannot build it. Touches nothing in the project. */
        Applied prepare(Mutation mutation) throws IOException;

        /** Run the tests against the applied mutant; return early if {@code stop} is set (the answer is then never read). */
        Results trial(Applied mutant, List<String> tests, List<List<String>> groups, Long boundMs, AtomicBoolean stop)
                throws IOException;
    }

    private static final List<String> RELATIONS = Arrays.asList("==", "!=", "<", ">=", ">", "<=", "in", "not in", "is", "is not");
    private static final List<String> KINDS = Arrays.asList("comparison", "branch", "return");
    private static final List<String> RETURNS = Arrays.asList("boolean", "numeric", "other", "nothing");
    private static final List<String> INSTRUCTIONS = Arrays.asList(
            "replace_relation", "negate_condition", "never_match", "negate_value", "next_value", "no_value", "some_value");

    private final Handler handler;
    private final BufferedReader source;
    private final PrintStream sink;
    private final Object writing = new Object();
    private final Object guard = new Object();
    private final BlockingQueue<Object[]> work = new LinkedBlockingQueue<Object[]>();
    private final Map<String, AtomicBoolean> cancelled = new ConcurrentHashMap<String, AtomicBoolean>();
    private final CountDownLatch finished = new CountDownLatch(1);
    private Path root;
    private final Map<String, Object[]> mutants = new LinkedHashMap<String, Object[]>();   // handle -> {mutation, mutant}
    private String applied;
    private long issued;
    private volatile String running;       // the request being served, as JSON, so a lease that runs out can stop it

    WireServer(Handler handler, InputStream source, PrintStream sink) {
        this.handler = handler;
        this.source = new BufferedReader(new InputStreamReader(source, StandardCharsets.UTF_8));
        this.sink = sink;
    }

    // ---- the two threads ------------------------------------------------------------------------------------------------

    int serve() throws IOException {
        Thread executor = new Thread(new Runnable() {
            public void run() { execute(); }
        }, "wire-executor");
        executor.setDaemon(true);
        executor.start();
        boolean over = false;
        for (String line; (line = source.readLine()) != null && !over; ) {
            read(line.trim());
            over = finished.getCount() == 0;
        }
        if (!over) {
            // The input closed: a lease that has run out. What is running is stopped, because nobody is left to read it; what
            // was already sent and has not begun is still answered, as a client that wrote its requests and closed expects.
            String serving = running;
            AtomicBoolean event = serving == null ? null : cancelled.get(serving);
            if (event != null) event.set(true);
            work.add(new Object[0]);
        }
        try {
            finished.await(DRAIN_SECONDS, TimeUnit.SECONDS);
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
        }
        putBack(null);
        synchronized (guard) {
            for (Object[] held : new ArrayList<Object[]>(mutants.values())) ((Applied) held[1]).revert();
            mutants.clear();
        }
        return 0;
    }

    private void read(String raw) {
        if (raw.isEmpty()) return;
        Object parsed;
        try {
            parsed = Json.parse(raw);
        } catch (Json.Malformed notJson) {
            error(null, PARSE_ERROR, "not JSON");
            return;
        }
        if (!(parsed instanceof Map)) {
            error(null, INVALID_REQUEST, "a request is an object");
            return;
        }
        @SuppressWarnings("unchecked")
        Map<String, Object> message = (Map<String, Object>) parsed;
        Object method = message.get("method"), id = message.get("id");
        boolean wellFormedId = id instanceof Long || id instanceof String;
        if (!(method instanceof String) || (message.containsKey("id") && id != null && !wellFormedId)) {
            error(wellFormedId ? id : null, INVALID_REQUEST, "not a request");
            return;
        }
        if (method.equals("cancel")) {
            Object params = message.get("params");
            Object which = params instanceof Map ? ((Map<?, ?>) params).get("id") : null;
            AtomicBoolean event = cancelled.get(Json.write(which));
            if (event != null) event.set(true);
            return;
        }
        if (message.containsKey("id")) cancelled.put(Json.write(id), new AtomicBoolean(false));
        work.add(new Object[]{message, method, id});
    }

    private void execute() {
        while (true) {
            Object[] item;
            try {
                item = work.take();
            } catch (InterruptedException interrupted) {
                finished.countDown();
                return;
            }
            if (item.length == 0) {
                finished.countDown();
                return;
            }
            @SuppressWarnings("unchecked")
            Map<String, Object> message = (Map<String, Object>) item[0];
            String method = (String) item[1];
            Object id = item[2];
            boolean asked = message.containsKey("id");
            running = asked ? Json.write(id) : null;
            try {
                Object params = message.containsKey("params") ? message.get("params") : new LinkedHashMap<String, Object>();
                if (!(params instanceof Map)) throw new Refused("params is an object");
                @SuppressWarnings("unchecked")
                Map<String, Object> given = (Map<String, Object>) params;
                Object result = dispatch(method, given, id);
                if (asked) answer(id, result);
            } catch (Refused refusal) {
                if (asked) error(id, refusal.code, refusal.getMessage());
            } catch (Exception failure) {    // a handler's bug is the request's failure, and the worker goes on
                if (asked) error(id, INTERNAL_ERROR, failure.getClass().getSimpleName() + ": " + failure.getMessage());
            } finally {
                if (asked) cancelled.remove(Json.write(id));
            }
            if (method.equals("shutdown")) {
                finished.countDown();
                return;
            }
        }
    }

    // ---- what a request means -------------------------------------------------------------------------------------------

    private Object dispatch(String method, Map<String, Object> params, Object id) throws IOException {
        if (method.equals("initialize")) return initialize(params);
        if (method.equals("shutdown")) {
            putBack(null);
            return new LinkedHashMap<String, Object>();
        }
        if (root == null) throw new Refused("initialize first", NOT_INITIALIZED);
        switch (method) {
            case "sites": return sites(params);
            case "mutant.prepare": return prepare(params);
            case "mutant.apply": return apply(params);
            case "mutant.revert": return revert(params);
            case "mutant.trial": return trial(params, id);
            default: throw new Refused("no method " + method, NO_SUCH_METHOD);
        }
    }

    private Object initialize(Map<String, Object> params) throws IOException {
        if (root != null) throw new Refused("already initialized", INVALID_REQUEST);
        Path asked;
        try {
            asked = Paths.get(needText(params, "root"));
        } catch (InvalidPathException nameless) {
            throw new Refused("root is not a folder");
        }
        if (!Files.isDirectory(asked)) throw new Refused("root is not a folder");
        handler.open(asked);
        root = asked;
        Map<String, Object> worker = new LinkedHashMap<String, Object>();
        worker.put("name", handler.name());
        worker.put("language", handler.language());
        Map<String, Object> capabilities = new LinkedHashMap<String, Object>();
        capabilities.put("instructions", handler.instructions());
        capabilities.put("concurrency", 1L);
        Map<String, Object> answer = new LinkedHashMap<String, Object>();
        answer.put("protocol", PROTOCOL);
        answer.put("worker", worker);
        answer.put("capabilities", capabilities);
        return answer;
    }

    private Object sites(Map<String, Object> params) throws IOException {
        List<Object> written = new ArrayList<Object>();
        for (Site site : handler.sites(names(params, "scope", false))) written.add(site.toWire());
        Map<String, Object> answer = new LinkedHashMap<String, Object>();
        answer.put("sites", written);
        return answer;
    }

    private Object prepare(Map<String, Object> params) throws IOException {
        Mutation mutation = mutation(needMap(params, "mutation"));
        if (!handler.instructions().contains(mutation.instruction))
            throw new Refused("this worker cannot render " + mutation.instruction);
        inside(mutation.site.file);
        Applied mutant = handler.prepare(mutation);
        Map<String, Object> answer = new LinkedHashMap<String, Object>();
        if (mutant == null) {
            answer.put("built", Boolean.FALSE);
            return answer;
        }
        String handle;
        synchronized (guard) {
            handle = "m" + (++issued);
            mutants.put(handle, new Object[]{mutation, mutant});
        }
        answer.put("built", Boolean.TRUE);
        answer.put("mutant", handle);
        return answer;
    }

    /** A mutation changes a file of the project and no other, whatever it is told: a path is written with {@code /}, and what
     *  it names, followed through any link, is a file beneath the project's root. */
    private void inside(String name) throws IOException {
        if (name.indexOf('\\') >= 0) throw new Refused("a mutation names a file inside the project");
        Path path;
        try {
            path = root.resolve(name);
        } catch (InvalidPathException nameless) {
            throw new Refused("a mutation names a file inside the project");
        }
        if (!Files.isRegularFile(path) || !path.toRealPath().startsWith(root.toRealPath()))
            throw new Refused("a mutation names a file inside the project");
    }

    private String known(Map<String, Object> params) {
        String handle = needText(params, "mutant");
        synchronized (guard) {
            if (!mutants.containsKey(handle)) throw new Refused("no such mutant");
        }
        return handle;
    }

    private Object apply(Map<String, Object> params) throws IOException {
        String handle = known(params);
        Applied mutant;
        synchronized (guard) {
            if (applied != null) throw new Refused("a mutant is applied already", INVALID_REQUEST);
            applied = handle;                  // before it goes down, so a failure part-way is still put back
            mutant = (Applied) mutants.get(handle)[1];
        }
        mutant.apply();
        return new LinkedHashMap<String, Object>();
    }

    private Object revert(Map<String, Object> params) {
        putBack(needText(params, "mutant"));
        return new LinkedHashMap<String, Object>();
    }

    /** Always safe: what is not applied has nothing to put back, and what is gone has nothing to say. */
    private void putBack(String handle) {
        Applied gone = null;
        synchronized (guard) {
            if (handle != null && !handle.equals(applied)) {
                Object[] held = mutants.remove(handle);
                if (held != null) gone = (Applied) held[1];
            } else if (applied != null) {
                gone = (Applied) mutants.remove(applied)[1];
                applied = null;
            }
        }
        if (gone != null) gone.revert();
    }

    private Object trial(Map<String, Object> params, Object id) throws IOException {
        String handle = known(params);
        List<String> tests = names(params, "tests", false);
        Object written = params.get("groups");
        if (written != null && !(written instanceof List)) throw new Refused("groups must be a list of lists of names");
        List<List<String>> groups = new ArrayList<List<String>>();
        if (written != null) {
            for (Object group : (List<?>) written) {
                Map<String, Object> one = new LinkedHashMap<String, Object>();
                one.put("group", group);
                groups.add(names(one, "group", false));
            }
        }
        Object bound = params.get("bound_ms");
        if (bound != null && (!(bound instanceof Long) || (Long) bound < 0)) throw new Refused("bound_ms must be a number of milliseconds");
        Applied mutant;
        synchronized (guard) {
            if (!handle.equals(applied)) throw new Refused("the mutant is not applied", INVALID_REQUEST);
            mutant = (Applied) mutants.get(handle)[1];
        }
        AtomicBoolean stop = cancelled.get(Json.write(id));
        if (stop == null) stop = new AtomicBoolean(false);
        Results results = handler.trial(mutant, tests, groups, (Long) bound, stop);
        Map<String, Object> answer = new LinkedHashMap<String, Object>();
        if (stop.get()) return answer;
        Set<String> asked = new LinkedHashSet<String>(tests);
        answer.put("noticed", within(asked, results.noticed));
        answer.put("unfinished", within(asked, results.unfinished));
        answer.put("unstarted", within(asked, results.unstarted));
        if (results.reached != null) answer.put("reached", within(asked, results.reached));
        return answer;
    }

    /** What was reported, drawn from what was asked, in the order it was asked and each once. */
    private static List<Object> within(Set<String> asked, Set<String> reported) {
        List<Object> kept = new ArrayList<Object>();
        for (String test : asked) if (reported.contains(test)) kept.add(test);
        return kept;
    }

    // ---- reading what a client sent -------------------------------------------------------------------------------------

    private static String needText(Map<String, Object> params, String key) {
        Object value = params.get(key);
        if (!(value instanceof String)) throw new Refused(key + " must be str");
        return (String) value;
    }

    private static Map<String, Object> needMap(Map<String, Object> params, String key) {
        Object value = params.get(key);
        if (!(value instanceof Map)) throw new Refused(key + " must be dict");
        @SuppressWarnings("unchecked")
        Map<String, Object> map = (Map<String, Object>) value;
        return map;
    }

    private static List<String> names(Map<String, Object> params, String key, boolean optional) {
        Object value = params.get(key);
        if (value == null && optional) return new ArrayList<String>();
        if (!(value instanceof List)) throw new Refused(key + " must be a list of names");
        List<String> found = new ArrayList<String>();
        for (Object item : (List<?>) value) {
            if (!(item instanceof String)) throw new Refused(key + " must be a list of names");
            found.add((String) item);
        }
        return found;
    }

    private static Mutation mutation(Map<String, Object> written) {
        Object operator = written.get("operator");
        Site site = site(written.get("site"));
        if (!(operator instanceof String) || ((String) operator).isEmpty() || site == null)
            throw new Refused("a mutation names its operator and the site it changes");
        Object instruction = written.get("instruction");
        Object kind = instruction instanceof Map ? ((Map<?, ?>) instruction).get("type") : null;
        if (!INSTRUCTIONS.contains(kind)) throw new Refused("no instruction " + kind);
        String to = null;
        if (kind.equals("replace_relation")) {
            Object relation = ((Map<?, ?>) instruction).get("to");
            if (!RELATIONS.contains(relation)) throw new Refused("replace_relation to " + relation + ", which is no relation");
            to = (String) relation;
        }
        return new Mutation((String) operator, site, (String) kind, to);
    }

    /** A site as a client wrote it, or null where it is not one. A relation or a return it does not know is left off. */
    private static Site site(Object written) {
        if (!(written instanceof Map)) return null;
        Map<?, ?> map = (Map<?, ?>) written;
        Object kind = map.get("kind"), member = map.get("member"), file = map.get("file"), line = map.get("line"),
                position = map.get("position"), relation = map.get("relation"), returned = map.get("returned");
        if (!KINDS.contains(kind) || !(member instanceof String) || !(file instanceof String)) return null;
        if (!(line instanceof Long) || !(position instanceof Long)) return null;
        return new Site((String) kind, (String) member, (String) file, (Long) line, (Long) position,
                RELATIONS.contains(relation) ? (String) relation : null,
                RETURNS.contains(returned) ? (String) returned : null, Boolean.TRUE.equals(map.get("binds")));
    }

    // ---- speaking -------------------------------------------------------------------------------------------------------

    private void answer(Object id, Object result) {
        AtomicBoolean cut = cancelled.get(Json.write(id));
        Map<String, Object> body = new LinkedHashMap<String, Object>();
        body.put("jsonrpc", "2.0");
        body.put("id", id);
        if (cut != null && cut.get()) body.put("error", failure(CANCELLED, "cancelled"));
        else body.put("result", result);
        send(body);
    }

    private void error(Object id, long code, String message) {
        Map<String, Object> body = new LinkedHashMap<String, Object>();
        body.put("jsonrpc", "2.0");
        body.put("id", id);
        body.put("error", failure(code, message));
        send(body);
    }

    private static Map<String, Object> failure(long code, String message) {
        Map<String, Object> error = new LinkedHashMap<String, Object>();
        error.put("code", code);
        error.put("message", message);
        return error;
    }

    private void send(Map<String, Object> body) {
        synchronized (writing) {
            sink.print(Json.write(body) + "\n");
            sink.flush();
        }
    }

    /**
     * Serve on this process's own input and output. The protocol takes a private copy of standard output and anything else that
     * prints, a test among it, lands on standard error where a client logs it and not in the protocol.
     */
    static int serveStdio(Handler handler) throws IOException {
        PrintStream protocol = new PrintStream(new FileOutputStream(FileDescriptor.out), false, "UTF-8");
        System.setOut(System.err);
        ignoreInterrupt();
        return new WireServer(handler, System.in, protocol).serve();
    }

    /** A Ctrl-C belongs to the client, which cancels and then closes us. Asked for by name: the class is the JDK's own and not
     *  every runtime has it, and a runtime without it is one whose worker simply stops with the terminal's. */
    private static void ignoreInterrupt() {
        try {
            Class<?> signal = Class.forName("sun.misc.Signal"), handlerType = Class.forName("sun.misc.SignalHandler");
            Object signalInt = signal.getConstructor(String.class).newInstance("INT");
            signal.getMethod("handle", signal, handlerType).invoke(null, signalInt, handlerType.getField("SIG_IGN").get(null));
        } catch (Throwable absent) {
            // Nothing to do: see above.
        }
    }
}
