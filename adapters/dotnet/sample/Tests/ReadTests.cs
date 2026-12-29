using System;
using System.IO;
using System.Linq;
using PlumbSpec;
using Xunit;

namespace Sample.Tests
{
    /// <summary>
    /// What a test that inspects the artifact does, in each way a project's tests do it (dev07-1-3-sr19): each of these
    /// reads production and runs none of it, but for the one that then drives it and the ones that read what is not production
    /// or read in a way that is not seen.
    /// </summary>
    public class ReadTests
    {
        private static string Source() => Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "App", "App.cs");

        [Fact]
        [Proves("RD-1", "unit")]
        public void ReadsTheSourceOfTheArtifact() => Assert.Contains("class App", File.ReadAllText(Source()));

        [Fact]
        [Proves("RD-2", "unit")]
        public void ReadsTheMembersOfTheArtifact() => Assert.NotEmpty(typeof(App).GetMethods());

        [Fact]
        [Proves("RD-3", "unit")]
        public void ReadsTheArtifactAsAStream()
        {
            using var stream = new FileStream(Path.Combine(AppContext.BaseDirectory, "App.dll"), FileMode.Open);
            Assert.True(stream.Length > 0);
        }

        [Fact]
        [Proves("RD-4", "wiring")]
        public void ReadsTheArtifactAndThenDrivesIt()
        {
            Assert.NotEmpty(File.ReadAllBytes(Path.Combine(AppContext.BaseDirectory, "App.dll")));
            Assert.Equal(6, App.HandleRequest(3));
        }

        /// <summary>Running production is the stronger fact: a test that read it and then ran it outside every entry point ran it.</summary>
        [Fact]
        [Proves("RD-8", "unit")]
        public void ReadsTheArtifactAndThenRunsItOutsideEveryEntryPoint()
        {
            Assert.NotEmpty(File.ReadAllBytes(Path.Combine(AppContext.BaseDirectory, "App.dll")));
            Assert.Equal(4, App.Work(2));
        }

        [Fact]
        [Proves("RD-5", "unit")]
        public void ReadsTheMembersOfATestType() => Assert.NotEmpty(typeof(ReadTests).GetMethods());

        /// <summary>A way of reading that has no shim is not seen, and a read that is not seen is not a claim.</summary>
        [Fact]
        [Proves("RD-6", "unit")]
        public void ReadsTheArtifactWhereNothingSeesIt()
        {
            using var stream = new FileInfo(Path.Combine(AppContext.BaseDirectory, "App.dll")).OpenRead();
            Assert.True(stream.Length > 0);
        }

        [Fact]
        [Proves("RD-7", "unit")]
        public void ReadsTheAttributesOfTheArtifact() => Assert.NotNull(typeof(App).GetCustomAttributes(false));
    }
}
