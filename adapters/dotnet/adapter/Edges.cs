using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Reflection;
using System.Runtime.CompilerServices;

namespace PlumbSpec
{
    /// <summary>
    /// Which production member called which (`dev07-1-3`): the pairs the run took, once each, and never how often.
    ///
    /// <para>A woven method says its own name as it begins, and what is learned from that is which method of the runtime
    /// that name belongs to. A method that begins with a caller on the stack that is itself a known production method has
    /// been called by it. A caller that is the test, or the framework, is no edge: the far end of it is not in the system
    /// being drawn. The walk is bounded, because it runs at every production call and its cost may not grow with the depth
    /// of the stack; a decorator, a lambda or a generated frame puts a few frames of someone else's code in between.</para>
    ///
    /// <para>A woven method is never inlined into its caller (`AllowInlineSite`), because an inlined method has no frame of
    /// its own and is not said by anything.</para>
    /// </summary>
    internal static class Edges
    {
        /// <summary>How many frames above a production method are looked at for the production method that called it.</summary>
        private const int Depth = 8;

        private static readonly ConcurrentDictionary<MethodBase, string> Known = new();
        private static readonly ConcurrentDictionary<(string Caller, string Callee), byte> Drawn = new();

        /// <summary>Called by <see cref="Probe"/> as a woven method begins, and by nothing else: the frames above this one are
        /// the probe's, then the woven method's, then its callers.</summary>
        [MethodImpl(MethodImplOptions.NoInlining)]
        public static void Entered(string member)
        {
            var self = new StackFrame(2, false).GetMethod();
            if (self == null) return;
            Known[self] = member;
            for (var up = 3; up < 3 + Depth; up++)
            {
                var caller = new StackFrame(up, false).GetMethod();
                if (caller == null) return;
                if (!Known.TryGetValue(caller, out var named)) continue;
                // A member calling itself is no join, and a comprehension or a lambda calling out of its own method is the same.
                if (!string.Equals(named, member, StringComparison.Ordinal)) Drawn.TryAdd((named, member), 0);
                return;
            }
        }

        /// <summary>The pairs taken so far, in an order that does not depend on the order they were taken.</summary>
        public static IReadOnlyList<(string Caller, string Callee)> Taken() =>
            Drawn.Keys.OrderBy(e => e.Caller, StringComparer.Ordinal).ThenBy(e => e.Callee, StringComparer.Ordinal).ToList();
    }
}
