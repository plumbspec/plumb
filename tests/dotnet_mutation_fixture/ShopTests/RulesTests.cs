using System.Threading;
using Shop;
using Xunit;

namespace ShopTests
{
    public class RulesTests
    {
        [Fact] public void Allowed() => Assert.Equal("a", Rules.Allowed("a"));
    }

    public class SlowTests
    {
        [Fact] public void Forever() => Thread.Sleep(60000);
    }
}
