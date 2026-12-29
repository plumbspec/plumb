using Shop;
using Xunit;

namespace ShopTests
{
    public class CalcTests
    {
        [Fact] public void OverFive() => Assert.False(Calc.Over(5));
        [Fact] public void OverSix() => Assert.True(Calc.Over(6));
        [Fact] public void Name() => Assert.Equal("Shop.Calc", typeof(Calc).FullName);
    }
}
