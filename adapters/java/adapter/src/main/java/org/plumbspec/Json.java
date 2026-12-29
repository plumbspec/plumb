package org.plumbspec;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * JSON, read and written, for the one place this adapter speaks it: the mutation wire.
 *
 * <p>{@link RunFile} says an adapter that needs a parser has been given the wrong job, and for what the launcher
 * hands over, which is a handful of facts a line, that is right. The mutation wire is another thing: a client and a
 * worker in different languages exchange structured messages that have to be able to grow, and a format with no
 * structure to grow into is the thing the wire was designed to avoid. So this is small, written for the floor, and
 * held to the wire by the conformance suite rather than by its own tests: what it reads is what the suite sends and
 * what it writes is what the suite reads.
 *
 * <p>Objects read as {@link LinkedHashMap}, arrays as {@link List}, integers as {@link Long}, any other number as
 * {@link Double}. {@code null} is {@code null}, and a key holding it is still a key.
 */
final class Json {

    private Json() { }

    /** Text that is not JSON. */
    static final class Malformed extends Exception {
        Malformed(String why) { super(why); }
    }

    private static final int DEEPEST = 256;

    static Object parse(String text) throws Malformed {
        Reader reader = new Reader(text);
        Object value = reader.value(0);
        reader.space();
        if (reader.at < text.length()) throw new Malformed("text after the value");
        return value;
    }

    private static final class Reader {
        private final String text;
        private int at;

        Reader(String text) { this.text = text; }

        void space() {
            while (at < text.length() && " \t\r\n".indexOf(text.charAt(at)) >= 0) at++;
        }

        Object value(int depth) throws Malformed {
            if (depth > DEEPEST) throw new Malformed("nested too deep");
            space();
            if (at >= text.length()) throw new Malformed("nothing where a value should be");
            char c = text.charAt(at);
            if (c == '{') return object(depth);
            if (c == '[') return array(depth);
            if (c == '"') return string();
            if (text.startsWith("true", at)) { at += 4; return Boolean.TRUE; }
            if (text.startsWith("false", at)) { at += 5; return Boolean.FALSE; }
            if (text.startsWith("null", at)) { at += 4; return null; }
            return number();
        }

        Map<String, Object> object(int depth) throws Malformed {
            Map<String, Object> found = new LinkedHashMap<String, Object>();
            at++;
            space();
            if (peek() == '}') { at++; return found; }
            while (true) {
                space();
                if (peek() != '"') throw new Malformed("a key is a string");
                String key = string();
                space();
                if (peek() != ':') throw new Malformed("a key is followed by a colon");
                at++;
                found.put(key, value(depth + 1));
                space();
                char next = peek();
                at++;
                if (next == '}') return found;
                if (next != ',') throw new Malformed("members are separated by commas");
            }
        }

        List<Object> array(int depth) throws Malformed {
            List<Object> found = new ArrayList<Object>();
            at++;
            space();
            if (peek() == ']') { at++; return found; }
            while (true) {
                found.add(value(depth + 1));
                space();
                char next = peek();
                at++;
                if (next == ']') return found;
                if (next != ',') throw new Malformed("elements are separated by commas");
            }
        }

        String string() throws Malformed {
            StringBuilder built = new StringBuilder();
            at++;
            while (true) {
                if (at >= text.length()) throw new Malformed("a string that does not end");
                char c = text.charAt(at++);
                if (c == '"') return built.toString();
                if (c < 0x20) throw new Malformed("a control character in a string");
                if (c != '\\') { built.append(c); continue; }
                if (at >= text.length()) throw new Malformed("a string that does not end");
                char escaped = text.charAt(at++);
                switch (escaped) {
                    case '"': built.append('"'); break;
                    case '\\': built.append('\\'); break;
                    case '/': built.append('/'); break;
                    case 'b': built.append('\b'); break;
                    case 'f': built.append('\f'); break;
                    case 'n': built.append('\n'); break;
                    case 'r': built.append('\r'); break;
                    case 't': built.append('\t'); break;
                    case 'u':
                        if (at + 4 > text.length()) throw new Malformed("a short unicode escape");
                        try {
                            built.append((char) Integer.parseInt(text.substring(at, at + 4), 16));
                        } catch (NumberFormatException bad) {
                            throw new Malformed("a unicode escape that is not hexadecimal");
                        }
                        at += 4;
                        break;
                    default: throw new Malformed("no such escape");
                }
            }
        }

        Object number() throws Malformed {
            int from = at;
            if (peek() == '-') at++;
            while (at < text.length() && Character.isDigit(text.charAt(at))) at++;
            boolean whole = true;
            if (at < text.length() && text.charAt(at) == '.') {
                whole = false;
                at++;
                while (at < text.length() && Character.isDigit(text.charAt(at))) at++;
            }
            if (at < text.length() && (text.charAt(at) == 'e' || text.charAt(at) == 'E')) {
                whole = false;
                at++;
                if (at < text.length() && (text.charAt(at) == '+' || text.charAt(at) == '-')) at++;
                while (at < text.length() && Character.isDigit(text.charAt(at))) at++;
            }
            String digits = text.substring(from, at);
            try {
                return whole ? (Object) Long.valueOf(digits) : (Object) Double.valueOf(digits);
            } catch (NumberFormatException bad) {
                throw new Malformed("not a value");
            }
        }

        char peek() throws Malformed {
            if (at >= text.length()) throw new Malformed("the text ends where more was needed");
            return text.charAt(at);
        }
    }

    /** One message on one line: nothing in it is a newline, whatever it holds. */
    static String write(Object value) {
        StringBuilder out = new StringBuilder();
        write(value, out);
        return out.toString();
    }

    private static void write(Object value, StringBuilder out) {
        if (value == null) {
            out.append("null");
        } else if (value instanceof String) {
            string((String) value, out);
        } else if (value instanceof Boolean || value instanceof Long || value instanceof Integer) {
            out.append(value);
        } else if (value instanceof Map) {
            out.append('{');
            boolean first = true;
            for (Map.Entry<?, ?> entry : ((Map<?, ?>) value).entrySet()) {
                if (!first) out.append(',');
                first = false;
                string(String.valueOf(entry.getKey()), out);
                out.append(':');
                write(entry.getValue(), out);
            }
            out.append('}');
        } else if (value instanceof Iterable) {
            out.append('[');
            boolean first = true;
            for (Object item : (Iterable<?>) value) {
                if (!first) out.append(',');
                first = false;
                write(item, out);
            }
            out.append(']');
        } else {
            throw new IllegalArgumentException("no JSON for " + value.getClass().getName());
        }
    }

    private static void string(String text, StringBuilder out) {
        out.append('"');
        for (int i = 0; i < text.length(); i++) {
            char c = text.charAt(i);
            switch (c) {
                case '"': out.append("\\\""); break;
                case '\\': out.append("\\\\"); break;
                case '\n': out.append("\\n"); break;
                case '\r': out.append("\\r"); break;
                case '\t': out.append("\\t"); break;
                case '\b': out.append("\\b"); break;
                case '\f': out.append("\\f"); break;
                default:
                    // The line separators JSON allows and a line-reading client may not.
                    if (c < 0x20 || c == '\u2028' || c == '\u2029') out.append(String.format("\\u%04x", (int) c));
                    else out.append(c);
            }
        }
        out.append('"');
    }
}
