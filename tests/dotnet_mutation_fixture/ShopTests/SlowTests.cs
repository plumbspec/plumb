using System.Threading;
using Xunit;

namespace ShopTests
{
    /// <summary>
    /// A test that outlasts any bound, for the checks that a bound stops it. It is a file of its own because it is the one
    /// test here that takes a minute: a check that runs this project's tests and has no use for it leaves this file out of
    /// its copy, instead of waiting a minute for it.
    /// </summary>
    public class SlowTests
    {
        [Fact] public void Forever() => Thread.Sleep(60000);
    }
}
