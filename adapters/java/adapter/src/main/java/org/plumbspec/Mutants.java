package org.plumbspec;

import com.sun.source.tree.*;
import com.sun.source.util.*;

import javax.tools.*;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.*;

/**
 * Chapter 4's operators for Java: a minimal in-house AST mutation (`dev07-2-3`).
 *
 * Three source mutations — flip a comparison, negate a branch, swap a return — applied to the
 * tree the **JDK's own compiler** produces. `com.sun.source` is to Java what `ast` is to Python:
 * the language's own parser, already installed, with no PIT to take a version on. Same principle
 * as the JDWP observer, for the same reason.
 *
 * The edit is **positional, not a re-print**. Python can `ast.unparse` a mutated tree because the
 * result only has to run; here the file is recompiled in place, so a pretty-printer would rewrite
 * every line it touched and turn a one-token change into an unreadable diff for anyone who looked
 * at the tree mid-run. A mutant is the original source with exactly one span replaced.
 *
 * Nothing here compiles or runs anything — see {@link Mutation}.
 */
public final class Mutants {

    public static final String FLIP_COMPARISON = "flip-comparison";
    public static final String NEGATE_BRANCH = "negate-branch";
    public static final String SWAP_RETURN = "swap-return";

    /** The whole set (`dev07-2-3`), and the same three the Python adapter applies. */
    public static final List<String> OPERATORS =
            java.util.Arrays.asList(FLIP_COMPARISON, NEGATE_BRANCH, SWAP_RETURN);

    /** One mutated rendering of a file, and where the change was made. */
    public static final class Mutant {
        private final String operator, where, source;
        private final long line;

        public Mutant(String operator, String where, long line, String source) {
            this.operator = operator; this.where = where; this.line = line; this.source = source;
        }

        public String operator() { return operator; }
        public String where() { return where; }
        public long line() { return line; }
        public String source() { return source; }
    }

    /** Each comparison and its negation — never a neighbour, which survives on the boundary case
     *  a test is most likely to use (`dev07-2-4`). */
    private static final Map<Tree.Kind, String[]> COMPARISONS = new java.util.HashMap<Tree.Kind, String[]>();
    static {
        COMPARISONS.put(Tree.Kind.EQUAL_TO,           new String[]{"==", "!="});
        COMPARISONS.put(Tree.Kind.NOT_EQUAL_TO,       new String[]{"!=", "=="});
        COMPARISONS.put(Tree.Kind.LESS_THAN,          new String[]{"<",  ">="});
        COMPARISONS.put(Tree.Kind.GREATER_THAN_EQUAL, new String[]{">=", "<"});
        COMPARISONS.put(Tree.Kind.GREATER_THAN,       new String[]{">",  "<="});
        COMPARISONS.put(Tree.Kind.LESS_THAN_EQUAL,    new String[]{"<=", ">"});
    }

    private static final Set<String> NUMERIC =
            new java.util.HashSet<String>(java.util.Arrays.asList(
                    "int", "long", "short", "byte", "char", "float", "double"));

    /**
     * One place a mutation can be made, described and not yet made (`dev07-2-3`).
     *
     * <p>What the wire calls a site: its {@code kind}, where it is, and just enough about it that an instruction can be
     * chosen and rendered without reading the tree again. {@code position} is the site's place among <em>every</em> site
     * of its file, in the order the tree is walked, so it belongs to the file and not to whatever scope was asked about.
     */
    static final class Found {
        static final String COMPARISON = "comparison", BRANCH = "branch", RETURN = "return";

        final String kind, member, relation, returned, returnType;
        final boolean binds;
        final long line;
        final int position, from, to, at;

        Found(String kind, String member, String relation, String returned, String returnType, boolean binds,
              long line, int position, int from, int to, int at) {
            this.kind = kind; this.member = member; this.relation = relation; this.returned = returned;
            this.returnType = returnType; this.binds = binds; this.line = line; this.position = position;
            this.from = from; this.to = to; this.at = at;
        }

        String operator() {
            return kind.equals(COMPARISON) ? FLIP_COMPARISON : kind.equals(BRANCH) ? NEGATE_BRANCH : SWAP_RETURN;
        }
    }

    /** What to do at a site, in the words of the wire. */
    static final class Instruction {
        final String type, to;

        Instruction(String type, String to) { this.type = type; this.to = to; }
    }

    /** The mutated text of a span, and whether it already carries its own reach probe. */
    private static final class Rendered {
        final String text;
        final boolean probed;

        Rendered(String text, boolean probed) { this.text = text; this.probed = probed; }
    }

    /** A site that does not take the instruction it was given. */
    static final class Unfit extends Exception {
        Unfit(String why) { super(why); }
    }

    /** The instruction a site gets when nothing else is asked: what the three operators have always done. */
    static Instruction usual(Found site) {
        if (site.kind.equals(Found.COMPARISON)) {
            for (String[] pair : COMPARISONS.values()) if (pair[0].equals(site.relation)) return new Instruction("replace_relation", pair[1]);
            return new Instruction("replace_relation", site.relation);
        }
        if (site.kind.equals(Found.BRANCH)) return new Instruction(site.binds ? "never_match" : "negate_condition", null);
        return new Instruction(site.returned.equals("boolean") ? "negate_value"
                : site.returned.equals("numeric") ? "next_value" : "no_value", null);
    }

    /** Every instruction this adapter can render. {@code some_value} is not one: Java has no bare {@code return} to give one to. */
    static final List<String> INSTRUCTIONS = java.util.Arrays.asList(
            "replace_relation", "negate_condition", "never_match", "negate_value", "next_value", "no_value");

    /** The file with the site's span replaced as the instruction says, or why this site cannot take it. */
    static String render(String source, Found site, Instruction instruction) throws Unfit {
        Rendered made = rendered(source, site, instruction);
        return source.substring(0, site.from) + (made.probed ? made.text : reached(made.text)) + source.substring(site.to);
    }

    private static Rendered rendered(String source, Found site, Instruction instruction) throws Unfit {
        String written = source.substring(site.from, site.to);
        switch (instruction.type) {
            case "replace_relation": {
                if (!site.kind.equals(Found.COMPARISON)) throw new Unfit("replace_relation changes a comparison");
                boolean known = false;
                for (String[] pair : COMPARISONS.values()) known |= pair[0].equals(instruction.to);
                if (!known) throw new Unfit("Java has no relation " + instruction.to);
                return new Rendered(source.substring(site.from, site.at) + instruction.to
                        + source.substring(site.at + site.relation.length(), site.to), false);
            }
            case "negate_condition":
                if (!site.kind.equals(Found.BRANCH)) throw new Unfit("negate_condition changes a branch");
                return new Rendered("!(" + written + ")", false);
            case "never_match":
                // The guard that never matches rather than its negation (`dev07-2-3-sr09`): a conjunct that is always false
                // keeps every binding the condition introduces in scope where it was. The probe is a conjunct of its own,
                // in front, because a binding does not pass through an argument.
                if (!site.kind.equals(Found.BRANCH)) throw new Unfit("never_match changes a branch");
                return new Rendered("org.plumbspec.PlumbFlag.hit(true) && (" + written + ") && false", true);
            case "negate_value":
                if (!site.kind.equals(Found.RETURN)) throw new Unfit("negate_value changes a returned value");
                return new Rendered("!(" + written + ")", false);
            case "next_value":
                if (!site.kind.equals(Found.RETURN)) throw new Unfit("next_value changes a returned value");
                // The cast matters for the narrow types: `char + 1` is an `int`, and a mutant that does not compile has
                // told you nothing about the test.
                return new Rendered("(" + site.returnType + ")((" + written + ") + 1)", false);
            case "no_value":
                if (!site.kind.equals(Found.RETURN)) throw new Unfit("no_value changes a returned value");
                return new Rendered("null", false);
            default:
                throw new Unfit("no instruction " + instruction.type);
        }
    }

    private Mutants() { }

    /**
     * Every mutant of {@code file} within the named methods, one site at a time.
     *
     * {@code scope} holds {@code Class#method} names exactly as the JVM reports them, because
     * they arrive from the observer, which reads them off live frames. A name this cannot match
     * is a method that can never be mutated, so the two spellings have to be the same one.
     */
    public static List<Mutant> of(Path file, Set<String> scope) throws IOException {
        String source = Text.read(file);
        List<Mutant> found = new ArrayList<>();
        for (Found site : describe(file, source)) {
            if (!scope.contains(site.member)) continue;
            try {
                found.add(new Mutant(site.operator(), site.member, site.line, render(source, site, usual(site))));
            } catch (Unfit never) {
                throw new IllegalStateException("a site is given the instruction it would usually get", never);
            }
        }
        return found;
    }

    /**
     * The mutated expression, wrapped so the run can say whether it was ever evaluated (`dev07-2-4`).
     *
     * <p>A survivor nobody reached is not a weak test. A method is scoped whole, so a story whose
     * test sends one kind of event gets mutants on the guard clauses for every other kind — lines
     * it never enters, and mutants it could not kill however good it were. Reporting those beside
     * real gaps sends a reader to strengthen a test against code it was never going to run.
     *
     * <p>{@code PlumbFlag.hit} returns its argument and records that it was called, so the mutant's
     * behaviour is what it would have been: exactly one call, on exactly the line in question, and
     * no coverage tool taken on (`dev07-1-3`). Unlike equivalence — undecidable, and open as `dev07-2-4` —
     * this is a fact the run can simply observe.
     */
    private static String reached(String mutation) {
        return "org.plumbspec.PlumbFlag.hit(" + mutation + ")";
    }

    /** How many mutants {@link #of} would yield, without building any of their sources —
     *  a cost estimate that costs as much as the run is not an estimate (`dev07-2-2`). */
    public static int count(Path file, Set<String> scope) throws IOException {
        int counted = 0;
        for (Found site : describe(file, Text.read(file))) if (scope.contains(site.member)) counted++;
        return counted;
    }

    /** Every site of the file, in the order the tree is walked, each numbered by its place in that order. */
    static List<Found> describe(Path file, String source) throws IOException {
        JavaCompiler compiler = ToolProvider.getSystemJavaCompiler();
        try (StandardJavaFileManager files = compiler.getStandardFileManager(null, null, null)) {
            JavacTask task = (JavacTask) compiler.getTask(
                    null, files, diagnostic -> { }, java.util.Collections.emptyList(), null,
                    files.getJavaFileObjects(file.toFile()));
            CompilationUnitTree unit = task.parse().iterator().next();
            Collector collector = new Collector(unit, Trees.instance(task).getSourcePositions(), source);
            collector.scan(unit, null);
            return collector.found;
        }
    }

    /** Walks the tree carrying just enough context to know where it is and what may be returned. */
    private static final class Collector extends TreeScanner<Void, Void> {

        private final CompilationUnitTree unit;
        private final SourcePositions positions;
        private final String source;
        private final List<Found> found = new ArrayList<>();
        private final Deque<String> classes = new ArrayDeque<>();
        private String method;
        private String returns;

        Collector(CompilationUnitTree unit, SourcePositions positions, String source) {
            this.unit = unit;
            this.positions = positions;
            this.source = source;
        }

        @Override
        public Void visitClass(ClassTree node, Void ignored) {
            // `Outer$Inner`, matching what the JVM calls it — the observer's names come from live
            // frames, and a name that does not match is a method that can never be scoped in.
            String prefix = classes.isEmpty()
                    ? (unit.getPackageName() == null ? "" : unit.getPackageName() + ".")
                    : classes.peek() + "$";
            classes.push(prefix + node.getSimpleName());
            try {
                return super.visitClass(node, ignored);
            } finally {
                classes.pop();
            }
        }

        @Override
        public Void visitMethod(MethodTree node, Void ignored) {
            String outer = method, outerReturns = returns;
            method = node.getName().toString();
            returns = node.getReturnType() == null ? null : node.getReturnType().toString();
            try {
                return super.visitMethod(node, ignored);
            } finally {
                method = outer;
                returns = outerReturns;
            }
        }

        /** Inside a method: a field initialiser has no member to be named by, and so nothing to be scoped by. */
        private boolean inMethod() {
            return method != null && !classes.isEmpty();
        }

        @Override
        public Void visitBinary(BinaryTree node, Void ignored) {
            String[] pair = COMPARISONS.get(node.getKind());
            if (pair != null && inMethod()) {
                // The operator token is whatever sits between the two operands. Searching that gap
                // for the operator we already know is there cannot collide with anything else.
                int leftEnd = (int) positions.getEndPosition(unit, node.getLeftOperand());
                int rightStart = (int) positions.getStartPosition(unit, node.getRightOperand());
                int at = source.indexOf(pair[0], leftEnd);
                int from = (int) positions.getStartPosition(unit, node);
                int to = (int) positions.getEndPosition(unit, node);
                // THE WHOLE COMPARISON, not the operator token alone: the probe that says whether this mutant was ever
                // reached has to wrap an expression, and `>=` is not one.
                if (at >= 0 && at < rightStart && from >= 0 && to > from && at >= from)
                    add(Found.COMPARISON, pair[0], null, null, false, from, to, at);
            }
            return super.visitBinary(node, ignored);
        }

        @Override
        public Void visitIf(IfTree node, Void ignored) {
            branch(node.getCondition());
            return super.visitIf(node, ignored);
        }

        @Override
        public Void visitWhileLoop(WhileLoopTree node, Void ignored) {
            branch(node.getCondition());
            return super.visitWhileLoop(node, ignored);
        }

        /** The condition's *inner* expression: `if` keeps its own parentheses, so negating the parenthesized tree itself
         *  would produce `if !(x)` and fail to compile. */
        private void branch(ExpressionTree condition) {
            if (!inMethod()) return;
            ExpressionTree inner = condition instanceof ParenthesizedTree
                    ? ((ParenthesizedTree) condition).getExpression() : condition;
            int from = (int) positions.getStartPosition(unit, inner);
            int to = (int) positions.getEndPosition(unit, inner);
            if (from < 0 || to <= from) return;
            add(Found.BRANCH, null, null, null, bindsWhenTrue(inner), from, to, -1);
        }

        /** Whether this condition introduces a pattern binding in the branch taken when it is
         *  true — a pattern at the top, or in a conjunct, never under a negation or an `||`, where
         *  the binding is introduced for the other branch or for none. */
        private boolean bindsWhenTrue(Tree condition) {
            if (condition instanceof ParenthesizedTree)
                return bindsWhenTrue(((ParenthesizedTree) condition).getExpression());
            if (condition.getKind() == Tree.Kind.CONDITIONAL_AND) {
                BinaryTree both = (BinaryTree) condition;
                return bindsWhenTrue(both.getLeftOperand()) || bindsWhenTrue(both.getRightOperand());
            }
            if (condition instanceof InstanceOfTree) {
                // `getPattern` arrived with patterns at Java 16, and this is compiled for Java 8,
                // so it is asked for by name. A runtime without it cannot have parsed a pattern.
                try {
                    return InstanceOfTree.class.getMethod("getPattern").invoke(condition) != null;
                } catch (ReflectiveOperationException absent) {
                    return false;
                }
            }
            return false;
        }

        @Override
        public Void visitReturn(ReturnTree node, Void ignored) {
            if (node.getExpression() != null && inMethod()) {
                int from = (int) positions.getStartPosition(unit, node.getExpression());
                int to = (int) positions.getEndPosition(unit, node.getExpression());
                if (from >= 0 && to > from) {
                    // A different value of the same type, read off the method's *declared* return type. Syntactic on
                    // purpose: it needs no attribution pass and works on a file that does not currently compile.
                    String kind = "boolean".equals(returns) ? "boolean" : NUMERIC.contains(returns) ? "numeric" : "other";
                    // **An identity mutant is worse than a missing one.** `null` for `null` compiles, runs, and no test
                    // can notice it, so it would be a survivor forever, capping the story's ratio however strong the
                    // tests get. Not a site at all: found by an adopter chasing survivors by name, with a `diff`.
                    if (!(kind.equals("other") && source.substring(from, to).equals("null")))
                        add(Found.RETURN, null, kind, returns, false, from, to, -1);
                }
            }
            return super.visitReturn(node, ignored);
        }

        private void add(String kind, String relation, String returned, String returnType, boolean binds,
                         int from, int to, int at) {
            found.add(new Found(kind, Name.of(classes.peek(), method), relation, returned, returnType, binds,
                    unit.getLineMap().getLineNumber(from), found.size(), from, to, at));
        }
    }
}
