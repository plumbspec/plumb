/// <summary>
/// Loads this assembly into a process the test run started, before that process's own code runs
/// (<c>dev07-1-4-sr7</c>).
/// </summary>
/// <remarks>
/// Woven code calls into this assembly, and a process that is not the testhost has no other way to
/// find it: the program a test starts as a scheduler or a shell would, with the weave in its
/// production code, died on <c>FileNotFoundException</c> at the first entry point it reached. A
/// startup hook is the runtime's own channel for this, taken from an environment variable every
/// process inherits. Loading is the whole of it, so there is nothing to do here.
/// </remarks>
internal static class StartupHook
{
    public static void Initialize() { }
}
