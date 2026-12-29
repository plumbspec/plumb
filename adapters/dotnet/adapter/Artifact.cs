using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Reflection.Metadata;
using System.Reflection.PortableExecutable;

namespace PlumbSpec
{
    /// <summary>
    /// What the production artifact is, to a test that reads it as data (<c>dev07-1-3-sr19</c>): the production assemblies' own
    /// files, their symbol files, and the source files those name — a file a project's tests read to check how it is made —
    /// and the assemblies a test reads by reflection.
    /// </summary>
    /// <remarks>
    /// Said by what the run loaded from where, and never by a file's name: which assemblies are production is the project's to
    /// say (<c>production</c>), and where their source is, is what their own symbols say. Rebuilt when another production
    /// assembly has loaded since. A read made before the assembly it reads has loaded is not seen, which withholds the claim and
    /// never grants it.
    /// </remarks>
    internal static class Artifact
    {
        private static readonly object Gate = new();
        private static readonly string[] Production = Declared();
        private static HashSet<string> files = new(StringComparer.Ordinal);
        private static int known = -1;

        private static string[] Declared()
        {
            var plan = Environment.GetEnvironmentVariable("PLUMB_PLAN");
            if (string.IsNullOrEmpty(plan) || !File.Exists(plan)) return Array.Empty<string>();
            return File.ReadAllLines(plan).Select(l => l.Split('\t')).Where(f => f.Length > 1 && f[0] == "production")
                       .Select(f => f[1]).ToArray();
        }

        /// <summary>Whether this assembly is the project's production code.</summary>
        public static bool Is(Assembly assembly)
        {
            var name = assembly.GetName().Name;
            return name != null && Production.Any(p => Planning.Matches(name, p));
        }

        /// <summary>Whether a test reading this path is reading the production artifact.</summary>
        public static bool Is(string? path)
        {
            if (string.IsNullOrEmpty(path)) return false;
            string full;
            try { full = Path.GetFullPath(path); }
            catch (Exception failed) when (failed is ArgumentException or NotSupportedException or PathTooLongException) { return false; }
            lock (Gate)
            {
                // Again whenever another production assembly has loaded.
                var loaded = AppDomain.CurrentDomain.GetAssemblies().Where(a => !a.IsDynamic && Is(a)).ToArray();
                if (loaded.Length != known)
                {
                    known = loaded.Length;
                    files = Named(loaded.Select(a => SafeLocation(a)).Where(l => l.Length > 0));
                }
                return files.Contains(full);
            }
        }

        private static string SafeLocation(Assembly assembly)
        {
            try { return assembly.Location; }
            catch (NotSupportedException) { return ""; }
        }

        private static HashSet<string> Named(IEnumerable<string> locations)
        {
            var found = new HashSet<string>(StringComparer.Ordinal);
            foreach (var location in locations)
            {
                found.Add(Path.GetFullPath(location));
                found.Add(Path.GetFullPath(Path.ChangeExtension(location, ".pdb")));
                foreach (var source in Sources(location)) found.Add(source);
            }
            return found;
        }

        /// <summary>The source files an assembly's symbols name; none, where it has no symbols.</summary>
        private static IEnumerable<string> Sources(string location)
        {
            var named = new List<string>();
            try
            {
                using var stream = new FileStream(location, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
                using var pe = new PEReader(stream);
                if (!pe.HasMetadata ||
                    !pe.TryOpenAssociatedPortablePdb(location, p => File.Exists(p) ? File.OpenRead(p) : null, out var provider, out _) ||
                    provider == null)
                    return named;
                using (provider)
                {
                    var pdb = provider.GetMetadataReader();
                    foreach (var handle in pdb.Documents)
                        named.Add(Path.GetFullPath(pdb.GetString(pdb.GetDocument(handle).Name)));
                }
            }
            catch (Exception failed) when (failed is IOException or BadImageFormatException or UnauthorizedAccessException
                                                or ArgumentException)
            {
                // Symbols that cannot be read name no source, and the files that are known are still the artifact.
            }
            return named;
        }
    }
}
