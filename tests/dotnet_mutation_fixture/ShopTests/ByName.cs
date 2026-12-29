using System;
using System.Collections.Generic;
using System.Linq;
using Xunit;
using Xunit.Abstractions;
using Xunit.Sdk;

[assembly: CollectionBehavior(DisableTestParallelization = true)]
[assembly: TestCollectionOrderer("ShopTests.ByName", "ShopTests")]

namespace ShopTests
{
    /// <summary>
    /// Runs one test at a time and the classes in the order of their names, so that which tests a bound leaves unstarted is the
    /// same on every run: <c>SlowTests</c> comes after every class but <c>Witnesses</c>.
    /// </summary>
    public class ByName : ITestCollectionOrderer
    {
        public IEnumerable<ITestCollection> OrderTestCollections(IEnumerable<ITestCollection> collections) =>
            collections.OrderBy(collection => collection.DisplayName, StringComparer.Ordinal);
    }
}
