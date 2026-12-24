using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection.Metadata;
using System.Reflection.PortableExecutable;

namespace PlumbSpec
{
    /// <summary>
    /// The subjects a test assembly's tests cite, read off its metadata with nothing loaded and
    /// nothing run (dev07-3-1-ur16, sr5).
    /// </summary>
    /// <remarks>
    /// A citation is the first argument of a <c>Proves</c> or <c>Informs</c> attribute, read by the
    /// attribute's name as <see cref="Citations"/> reads it, so the two cannot disagree about what
    /// a citation is. Only a test's own citations and its class's count: a citation on a method no
    /// runner will call is one the board would never see, and listing it would make this answer
    /// a different question from the board's.
    /// </remarks>
    internal static class CitedReader
    {
        public static SortedSet<string> Read(string assemblyPath)
        {
            var found = new SortedSet<string>(StringComparer.Ordinal);
            using var stream = File.OpenRead(assemblyPath);
            using var pe = new PEReader(stream);
            if (!pe.HasMetadata) throw new InvalidDataException($"{assemblyPath} carries no metadata");
            var md = pe.GetMetadataReader();
            foreach (var typeHandle in md.TypeDefinitions)
            {
                var type = md.GetTypeDefinition(typeHandle);
                var tests = type.GetMethods().Select(md.GetMethodDefinition)
                                .Where(m => Planning.IsTest(md, m)).ToList();
                if (tests.Count == 0) continue;
                Collect(md, type.GetCustomAttributes(), found);
                foreach (var test in tests) Collect(md, test.GetCustomAttributes(), found);
            }
            return found;
        }

        private static void Collect(MetadataReader md, CustomAttributeHandleCollection attributes,
                                    ISet<string> into)
        {
            foreach (var handle in attributes)
            {
                var attribute = md.GetCustomAttribute(handle);
                var owner = attribute.Constructor.Kind switch
                {
                    HandleKind.MemberReference => md.GetMemberReference((MemberReferenceHandle)attribute.Constructor).Parent,
                    HandleKind.MethodDefinition => md.GetMethodDefinition((MethodDefinitionHandle)attribute.Constructor).GetDeclaringType(),
                    _ => default(EntityHandle),
                };
                var name = owner.Kind switch
                {
                    HandleKind.TypeReference => Named(md, md.GetTypeReference((TypeReferenceHandle)owner)),
                    HandleKind.TypeDefinition => Planning.TypeName(md, (TypeDefinitionHandle)owner),
                    _ => null,
                };
                if (name != Citations.Proves && name != Citations.Informs) continue;
                var id = FirstString(md.GetBlobReader(attribute.Value));
                if (!string.IsNullOrEmpty(id)) into.Add(id!);
            }
        }

        private static string Named(MetadataReader md, TypeReference r) =>
            md.GetString(r.Namespace) + "." + md.GetString(r.Name);

        /// <summary>The first fixed argument of a custom attribute blob, when it is a string: a
        /// two-byte prolog, then a length-prefixed UTF-8 string, or 0xFF for null.</summary>
        private static string? FirstString(BlobReader blob)
        {
            if (blob.Length < 3 || blob.ReadUInt16() != 1) return null;
            return blob.ReadSerializedString();
        }
    }
}
