namespace Shop
{
    /// <summary>The program <c>tests/sample_parity</c> is, written in C#: one door, a helper only it reaches, and three leaves
    /// that helper calls. What every adapter draws over it has to be the same picture (<c>dev07-1-3-sr08</c>).</summary>
    public static class Parity
    {
        public static int HandleRequest(int n) { return Work(n); }

        public static int Work(int n) { return Dense(n) + Sparse(n) + (Ready(n) ? 0 : 0); }

        public static int Dense(int n)
        {
            switch (n)
            {
                case 1: return 1;
                case 2: return 3;
                case 3: return 5;
                default: return 0;
            }
        }

        public static int Sparse(int n)
        {
            switch (n)
            {
                case 1: return 9;
                case 500: return 2;
                case 100000: return 7;
                default: return 1;
            }
        }

        public static bool Ready(int n) { return "x".Length > n; }
    }
}
