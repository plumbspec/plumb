namespace Sample
{
    /// <summary>A second way in: a process started on its own. It takes the same entry point.</summary>
    public static class Program
    {
        public static int Main(string[] args) => App.HandleRequest(int.Parse(args[0])) == 4 ? 0 : 1;
    }
}
