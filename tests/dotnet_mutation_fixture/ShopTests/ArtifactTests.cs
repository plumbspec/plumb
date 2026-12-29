using System;
using System.IO;
using System.Linq;
using Shop;
using Xunit;

namespace ShopTests
{
    /// <summary>What a test that reads the artifact does (<c>dev07-1-3-sr19</c>).</summary>
    public class ArtifactTests
    {
        private static string Beside(string name) => Path.Combine(AppContext.BaseDirectory, name);

        [Fact] public void ReadsTheArtifact() => Assert.NotEmpty(File.ReadAllBytes(Beside("Shop.dll")));
        [Fact] public void ReadsTheSymbolsOfTheArtifact() => Assert.NotEmpty(File.ReadAllBytes(Beside("Shop.pdb")));
        [Fact] public void ReadsTheTypesOfTheArtifact() => Assert.Contains(typeof(Calc).Assembly.GetTypes(), t => t.Name == "Calc");
        /// <summary>
        /// The artifact is more than what had loaded when the first read was asked about: a second production assembly is read
        /// after a test has asked for a type of it, and the answer for the file is the one the assembly gives once it has loaded.
        /// </summary>
        [Fact]
        public void ReadsAnAssemblyThatLoadedAfterTheFirstRead()
        {
            File.ReadAllBytes(Beside("ShopTests.dll"));          // the first read: what is production is worked out here
            Assert.Equal("Extras", typeof(Extras.Marker).Assembly.GetName().Name);    // and now another production assembly loads
            Assert.NotEmpty(File.ReadAllBytes(Beside("Extras.dll")));
        }

        [Fact] public void ReadsATestsOwnFile() => Assert.NotEmpty(File.ReadAllBytes(Beside("ShopTests.dll")));
    }

    public class RecursionTests
    {
        [Fact] public void CountsDown() => Assert.Equal(0, Recursion.Down(3));
    }
}
