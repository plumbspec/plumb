package org.plumbspec;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;

/**
 * Put back whatever an interrupted mutation run left on disk (``dev07-2-3``).
 *
 * <p>Apart from {@link Mutate} on purpose. A leftover mutant corrupts the <b>test run</b> first of
 * all, so this is called before the tests on every ordinary board — a board that is not mutating
 * still has to recover from one that was. Mutation itself needs a compiler the adapter's floor
 * does not carry (``dev07-3-1-sr3``); recovery needs a file, so it holds at the floor and an
 * ordinary run never reaches for what is not there.
 */
final class Rescue {

    private Rescue() { }

    /** Where the original is parked while a mutant stands in for it. */
    static final String PARKED = ".plumb-mutation-rescue";

    /**
     * Park the file's own bytes, after a header naming where they go: `<path>\n<bytes>`.
     *
     * <p>Bytes, never a string (`dev07-2-3-sr10`). A string is a decision about an encoding, and
     * this one was the machine's default: under a default that was not UTF-8 the original came back
     * as other characters, and a file that was not UTF-8 to begin with came back wrong under any.
     * The Python adapter parks the same shape from bytes, and either can recover the other's.
     */
    static void park(Path build, Path file, byte[] original) throws IOException {
        byte[] header = (file.toAbsolutePath() + "\n").getBytes(StandardCharsets.UTF_8);
        byte[] held = new byte[header.length + original.length];
        System.arraycopy(header, 0, held, 0, header.length);
        System.arraycopy(original, 0, held, header.length, original.length);
        Files.write(build.resolve(PARKED), held);
    }

    /** Put back whatever was parked, and say which file it was. Null when nothing was. */
    static Path restore(Path build) throws IOException {
        Path parked = build.resolve(PARKED);
        if (!Files.isRegularFile(parked)) return null;
        byte[] held = Files.readAllBytes(parked);
        int split = 0;
        while (split < held.length && held[split] != '\n') split++;
        Path file = Paths.get(new String(held, 0, split, StandardCharsets.UTF_8));
        Files.write(file, java.util.Arrays.copyOfRange(held, split + 1, held.length));
        Files.delete(parked);
        return file;
    }
}
