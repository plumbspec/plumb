package org.plumbspec;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;

/**
 * Put back whatever an interrupted mutation run of an earlier release left on disk (``dev07-2-3``).
 *
 * <p>Nothing here parks anything any more: a mutant is compiled from memory into a folder of the mutation worker's own and the
 * project's source is never written to, so no run leaves a file to put back. What a run of an earlier release left is still on
 * disk, though, and a leftover mutant corrupts the <b>test run</b> first of all, so this is called before the tests on every
 * ordinary board. It needs a file and no compiler, so it holds at the adapter's floor (``dev07-3-1-sr3``).
 */
final class Rescue {

    private Rescue() { }

    /** Where the original is parked while a mutant stands in for it. */
    static final String PARKED = ".plumb-mutation-rescue";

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
