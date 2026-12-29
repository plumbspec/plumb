using Shop;
using Xunit;

namespace ShopTests
{
    public class ParityTests
    {
        [Fact] public void TheDoorAnswers() => Assert.Equal(3 + 1 + 0, Parity.HandleRequest(2));
    }
}
