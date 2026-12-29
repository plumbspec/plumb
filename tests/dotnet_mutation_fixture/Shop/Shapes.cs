namespace Shop
{
    /// <summary>One of each shape of code a mutation changes, so each can be shown to become exactly what was asked of it.</summary>
    public static class Shapes
    {
        public static int Twice(int n) { return n * 2; }

        public static long Wide(long n) { return n + 1L; }

        public static double Half(double x) { return x / 2; }

        public static string Name(string n) { return n + "!"; }

        public static bool Same(int a, int b) { return a == b; }

        public static bool Differs(int a, int b) { return a != b; }

        public static bool AtLeast(int a, int b) { return a >= b; }

        public static int Count(int n)
        {
            var total = 0;
            for (var i = 0; i < n; i++) total += i;
            return total;
        }

        public static string Pick(int n) { return n > 1 ? "big" : "small"; }

        public static bool NonZero(uint n) { return n != 0; }

        public static bool NotNull(string s) { return s != null; }

        public static int Add(int a, int b) { return a + b; }

        /// <summary>A method the compiler turns into a state machine, whose plumbing is not the person's code.</summary>
        public static async System.Threading.Tasks.Task<int> Later(int n)
        {
            await System.Threading.Tasks.Task.Yield();
            return n > 2 ? 1 : 0;
        }

        // What an async method returns leaves by `SetResult`, not by `ret`: one of each kind of value, and the two that have none to change.
        public static async System.Threading.Tasks.Task<int> LaterTwice(int n)
        {
            await System.Threading.Tasks.Task.Yield();
            return n * 2;
        }

        public static async System.Threading.Tasks.Task<bool> LaterSame(int a, int b)
        {
            await System.Threading.Tasks.Task.Yield();
            return a == b;
        }

        public static async System.Threading.Tasks.Task<string> LaterName(string n)
        {
            await System.Threading.Tasks.Task.Yield();
            return n + "!";
        }

        public static async System.Threading.Tasks.ValueTask<int> LaterValue(int n)
        {
            await System.Threading.Tasks.Task.Yield();
            return n * 2;
        }

        /// <summary>No value leaves, so there is none to change.</summary>
        public static async System.Threading.Tasks.Task LaterNothing()
        {
            await System.Threading.Tasks.Task.Yield();
        }

        /// <summary>A null made null again is the same program, so it is not a mutant.</summary>
        public static async System.Threading.Tasks.Task<string> LaterNull()
        {
            await System.Threading.Tasks.Task.Yield();
            return null;
        }
    }
}
