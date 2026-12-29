using System;
using System.Reflection.Metadata;

namespace PlumbSpec
{
    /// <summary>
    /// What a method is called when a person asks about it: <c>Namespace.Type.Method</c>, as an entry point is declared
    /// (a nested type joined to its parent by <c>+</c>), whatever the compiler turned the method into.
    /// </summary>
    /// <remarks>
    /// An <c>async</c> method's body is the <c>MoveNext</c> of a type the compiler made, and a lambda's or a local
    /// function's is a method on a closure class: neither is something anyone wrote, so each is named for the method it
    /// came from and found under the type that method is in. One reading of that for the mutation worker, which names a
    /// member when it reports a site, and for the probe woven into production, which names the member a test drove: the
    /// two must spell a member the same way or a story's tests would never be matched to its sites.
    /// </remarks>
    internal static class Members
    {
        public static string Of(MetadataReader md, TypeDefinitionHandle type, MethodDefinition def)
        {
            var typeName = md.GetString(md.GetTypeDefinition(type).Name);
            var method = md.GetString(def.Name);
            var owner = type;
            var machine = Between(typeName);
            if (machine != null)
            {
                method = machine;
                owner = Outer(md, type);
            }
            else
            {
                var written = Between(method);
                if (written != null)
                {
                    method = written;
                    if (typeName.StartsWith("<>c", StringComparison.Ordinal)) owner = Outer(md, type);
                }
            }
            return Planning.TypeName(md, owner) + "." + method;
        }

        /// <summary>The name inside the angle brackets a compiler puts at the front of a name it made, or null.</summary>
        private static string? Between(string name)
        {
            if (name.Length < 3 || name[0] != '<') return null;
            var close = name.IndexOf('>');
            return close > 1 ? name.Substring(1, close - 1) : null;
        }

        private static TypeDefinitionHandle Outer(MetadataReader md, TypeDefinitionHandle type)
        {
            var declaring = md.GetTypeDefinition(type).GetDeclaringType();
            return declaring.IsNil ? type : declaring;
        }
    }
}
