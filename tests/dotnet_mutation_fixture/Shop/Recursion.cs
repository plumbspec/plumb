namespace Shop
{
    /// <summary>A member that calls itself: a join of nothing to itself, which no graph draws (<c>dev07-1-3-sr08</c>).</summary>
    public static class Recursion
    {
        public static int Down(int n) { return n <= 0 ? 0 : Down(n - 1); }
    }
}
