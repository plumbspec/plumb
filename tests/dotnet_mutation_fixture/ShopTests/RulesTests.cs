using Shop;
using Xunit;

namespace ShopTests
{
    public class RulesTests
    {
        [Fact] public void Allowed() => Assert.Equal("a", Rules.Allowed("a"));
    }
}
