using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using PlumbSpec;

/// <summary>The two sides of `dev07-1-4-sr7`, called as woven code calls them, one mode to a process.</summary>
public static class Harness
{
    private const string Drop = "PLUMB_DOORS_DROP";

    private static MethodInfo Internal(string name) =>
        typeof(Probe).GetMethod(name, BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic)!;

    private static bool Lends(ProcessStartInfo info) => info.Environment.ContainsKey(Drop);

    private static IReadOnlyList<string> Through(object scope) =>
        (IReadOnlyList<string>)scope.GetType().GetMethod("EnteredThroughAll")!.Invoke(scope, null)!;

    private static bool Elsewhere(object scope) =>
        (bool)scope.GetType().GetProperty("Elsewhere")!.GetValue(scope)!;

    public static int Main(string[] args)
    {
        switch (args[0])
        {
            case "window": return Window();
            case "tell": return Tell();
            default: return 2;
        }
    }

    /// <summary>The opening side: lent while a window is open, read as it closes, nobody's after.</summary>
    private static int Window()
    {
        var before = new ProcessStartInfo("true");
        Internal("Lend").Invoke(null, new object[] { before });
        Console.WriteLine("shut " + Lends(before));

        Probe.Begin(null, "Fixture.T", "m");
        var open = new ProcessStartInfo("true");
        Internal("Lend").Invoke(null, new object[] { open });
        var drop = Lends(open) ? open.Environment[Drop]! : "";
        Console.WriteLine("open " + (drop.Length > 0 && File.Exists(drop)));

        File.AppendAllText(drop, "B#door\nA#door\nB#door\n");
        var scope = Internal("Take").Invoke(null, new object[] { "Fixture.T.m" })!;
        Console.WriteLine("through " + string.Join(",", Through(scope)));
        Console.WriteLine("elsewhere " + Elsewhere(scope));
        Console.WriteLine("gone " + !File.Exists(drop));

        File.AppendAllText(drop, "Z#late\n");
        Console.WriteLine("late " + string.Join(",", Through(scope)));
        File.Delete(drop);

        var after = new ProcessStartInfo("true");
        Internal("Lend").Invoke(null, new object[] { after });
        Console.WriteLine("after " + Lends(after));
        return 0;
    }

    /// <summary>The child side, told where to put its doors by the environment it was started with.</summary>
    private static int Tell()
    {
        Probe.Enter("B#door");
        Probe.Enter("A#door");
        Probe.Enter("B#door");
        return 0;
    }
}
