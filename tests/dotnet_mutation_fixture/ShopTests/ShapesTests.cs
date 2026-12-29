using Shop;
using Xunit;

namespace ShopTests
{
    /// <summary>What each shape does as written.</summary>
    public class ShapesTests
    {
        [Fact] public void Twice() => Assert.Equal(6, Shapes.Twice(3));
        [Fact] public void Wide() => Assert.Equal(2L, Shapes.Wide(1L));
        [Fact] public void Half() => Assert.Equal(2.0, Shapes.Half(4.0));
        [Fact] public void Name() => Assert.Equal("a!", Shapes.Name("a"));
        [Fact] public void Same() { Assert.True(Shapes.Same(1, 1)); Assert.False(Shapes.Same(1, 2)); }
        [Fact] public void Differs() { Assert.False(Shapes.Differs(1, 1)); Assert.True(Shapes.Differs(1, 2)); }
        [Fact] public void AtLeast() { Assert.True(Shapes.AtLeast(2, 2)); Assert.False(Shapes.AtLeast(1, 2)); Assert.True(Shapes.AtLeast(3, 2)); }
        [Fact] public void Count() => Assert.Equal(6, Shapes.Count(4));
        [Fact] public void NonZero() { Assert.False(Shapes.NonZero(0)); Assert.True(Shapes.NonZero(1)); }
        [Fact] public void NotNull() { Assert.True(Shapes.NotNull("a")); Assert.False(Shapes.NotNull(null)); }
        [Theory]
        [InlineData(1, 2, 3)]
        [InlineData(2, 2, 4)]
        public void Sum(int a, int b, int expected) => Assert.Equal(expected, Shapes.Add(a, b));
        [Fact] public void Pick() { Assert.Equal("big", Shapes.Pick(2)); Assert.Equal("small", Shapes.Pick(0)); }
        [Fact] public async System.Threading.Tasks.Task LaterTwice() => Assert.Equal(6, await Shapes.LaterTwice(3));
        [Fact] public async System.Threading.Tasks.Task LaterSame() { Assert.True(await Shapes.LaterSame(1, 1)); Assert.False(await Shapes.LaterSame(1, 2)); }
        [Fact] public async System.Threading.Tasks.Task LaterName() => Assert.Equal("a!", await Shapes.LaterName("a"));
        [Fact] public async System.Threading.Tasks.Task LaterValue() => Assert.Equal(6, await Shapes.LaterValue(3));
    }

    /// <summary>
    /// What each shape does **when it has been changed as the mutation asked**, and so fails on the code as written: each
    /// passes only against its own mutant. A test that passes against a mutant shows the mutant is exactly the change asked
    /// for, and not one that merely broke the method — a method the runtime could not compile fails every test that calls it.
    /// </summary>
    public class Witnesses
    {
        [Fact] public void TwiceNext() => Assert.Equal(7, Shapes.Twice(3));
        [Fact] public void WideNext() => Assert.Equal(3L, Shapes.Wide(1L));
        [Fact] public void HalfNext() => Assert.Equal(3.0, Shapes.Half(4.0));
        [Fact] public void NameNone() => Assert.Null(Shapes.Name("a"));
        [Fact] public void SameFlipped() { Assert.False(Shapes.Same(1, 1)); Assert.True(Shapes.Same(1, 2)); }
        [Fact] public void DiffersFlipped() { Assert.True(Shapes.Differs(1, 1)); Assert.False(Shapes.Differs(1, 2)); }
        [Fact] public void AtLeastFlipped() { Assert.False(Shapes.AtLeast(2, 2)); Assert.True(Shapes.AtLeast(1, 2)); Assert.False(Shapes.AtLeast(3, 2)); }
        [Fact] public void CountFlipped() => Assert.Equal(0, Shapes.Count(4));
        [Fact] public void NonZeroFlipped() { Assert.True(Shapes.NonZero(0)); Assert.False(Shapes.NonZero(1)); }
        [Fact] public void NotNullFlipped() { Assert.False(Shapes.NotNull("a")); Assert.True(Shapes.NotNull(null)); }
        [Fact] public void PickFlipped() { Assert.Equal("small", Shapes.Pick(2)); Assert.Equal("big", Shapes.Pick(0)); }
        [Fact] public async System.Threading.Tasks.Task LaterTwiceNext() => Assert.Equal(7, await Shapes.LaterTwice(3));
        [Fact] public async System.Threading.Tasks.Task LaterSameNegated() { Assert.False(await Shapes.LaterSame(1, 1)); Assert.True(await Shapes.LaterSame(1, 2)); }
        [Fact] public async System.Threading.Tasks.Task LaterNameNone() => Assert.Null(await Shapes.LaterName("a"));
        [Fact] public async System.Threading.Tasks.Task LaterValueNext() => Assert.Equal(7, await Shapes.LaterValue(3));
    }
}
