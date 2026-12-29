using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Text;

namespace PlumbSpec
{
    /// <summary>
    /// The reads of the artifact, as the weave sees them (<c>dev07-1-3-sr19</c>): each call, in code the weave rewrote, to one of a
    /// short fixed list of ways to read a file or a type's members is retargeted to the shim here that stands in for it, and
    /// the shim says what was read before it reads it.
    /// </summary>
    /// <remarks>
    /// <para>The same reason the hand-offs go on the call (<see cref="Handoff"/>): the runtime's own libraries are not woven, so
    /// the aspect goes where the project's code makes the call, and a call to a read with no shim of its exact shape is left as it
    /// was. A read made by a library the weave did not reach — a loader handed a path — is not seen (<c>dev07-1-3-u12</c>), and
    /// a test whose only reads are those is <c>untouched</c> and never <c>inert</c>.</para>
    /// <para>Each shim has the target's signature exactly, as the hand-off shims do, so retargeting one is a token and, for an
    /// instance or a constructor, an opcode.</para>
    /// </remarks>
    public static class Reads
    {
        // ---- a file --------------------------------------------------------------------------------------------------------

        [StandsInFor(typeof(File), nameof(File.ReadAllText))]
        public static string ReadAllText(string path) { Probe.Read(path); return File.ReadAllText(path); }

        [StandsInFor(typeof(File), nameof(File.ReadAllText))]
        public static string ReadAllText(string path, Encoding encoding) { Probe.Read(path); return File.ReadAllText(path, encoding); }

        [StandsInFor(typeof(File), nameof(File.ReadAllBytes))]
        public static byte[] ReadAllBytes(string path) { Probe.Read(path); return File.ReadAllBytes(path); }

        [StandsInFor(typeof(File), nameof(File.ReadAllLines))]
        public static string[] ReadAllLines(string path) { Probe.Read(path); return File.ReadAllLines(path); }

        [StandsInFor(typeof(File), nameof(File.ReadAllLines))]
        public static string[] ReadAllLines(string path, Encoding encoding) { Probe.Read(path); return File.ReadAllLines(path, encoding); }

        [StandsInFor(typeof(File), nameof(File.ReadLines))]
        public static IEnumerable<string> ReadLines(string path) { Probe.Read(path); return File.ReadLines(path); }

        [StandsInFor(typeof(File), nameof(File.ReadLines))]
        public static IEnumerable<string> ReadLines(string path, Encoding encoding) { Probe.Read(path); return File.ReadLines(path, encoding); }

        [StandsInFor(typeof(File), nameof(File.OpenRead))]
        public static FileStream OpenRead(string path) { Probe.Read(path); return File.OpenRead(path); }

        [StandsInFor(typeof(File), nameof(File.OpenText))]
        public static StreamReader OpenText(string path) { Probe.Read(path); return File.OpenText(path); }

        [StandsInFor(typeof(File), nameof(File.Open))]
        public static FileStream Open(string path, FileMode mode) { Probe.Read(path); return File.Open(path, mode); }

        [StandsInFor(typeof(FileStream), ".ctor", Call.Constructor)]
        public static FileStream NewFileStream(string path, FileMode mode) { Probe.Read(path); return new FileStream(path, mode); }

        [StandsInFor(typeof(FileStream), ".ctor", Call.Constructor)]
        public static FileStream NewFileStream(string path, FileMode mode, FileAccess access)
        { Probe.Read(path); return new FileStream(path, mode, access); }

        [StandsInFor(typeof(StreamReader), ".ctor", Call.Constructor)]
        public static StreamReader NewStreamReader(string path) { Probe.Read(path); return new StreamReader(path); }

        [StandsInFor(typeof(StreamReader), ".ctor", Call.Constructor)]
        public static StreamReader NewStreamReader(string path, Encoding encoding)
        { Probe.Read(path); return new StreamReader(path, encoding); }

        // ---- a type's members, and an assembly's types -------------------------------------------------------------------------

        [StandsInFor(typeof(Type), nameof(Type.GetMethods), Call.Instance)]
        public static MethodInfo[] GetMethods(Type type) { Probe.Reflected(type); return type.GetMethods(); }

        [StandsInFor(typeof(Type), nameof(Type.GetMethods), Call.Instance)]
        public static MethodInfo[] GetMethods(Type type, BindingFlags flags) { Probe.Reflected(type); return type.GetMethods(flags); }

        [StandsInFor(typeof(Type), nameof(Type.GetMethod), Call.Instance)]
        public static MethodInfo? GetMethod(Type type, string name) { Probe.Reflected(type); return type.GetMethod(name); }

        [StandsInFor(typeof(Type), nameof(Type.GetMethod), Call.Instance)]
        public static MethodInfo? GetMethod(Type type, string name, BindingFlags flags)
        { Probe.Reflected(type); return type.GetMethod(name, flags); }

        [StandsInFor(typeof(Type), nameof(Type.GetProperties), Call.Instance)]
        public static PropertyInfo[] GetProperties(Type type) { Probe.Reflected(type); return type.GetProperties(); }

        [StandsInFor(typeof(Type), nameof(Type.GetProperty), Call.Instance)]
        public static PropertyInfo? GetProperty(Type type, string name) { Probe.Reflected(type); return type.GetProperty(name); }

        [StandsInFor(typeof(Type), nameof(Type.GetFields), Call.Instance)]
        public static FieldInfo[] GetFields(Type type) { Probe.Reflected(type); return type.GetFields(); }

        [StandsInFor(typeof(Type), nameof(Type.GetField), Call.Instance)]
        public static FieldInfo? GetField(Type type, string name) { Probe.Reflected(type); return type.GetField(name); }

        [StandsInFor(typeof(Type), nameof(Type.GetMembers), Call.Instance)]
        public static MemberInfo[] GetMembers(Type type) { Probe.Reflected(type); return type.GetMembers(); }

        [StandsInFor(typeof(Type), nameof(Type.GetConstructors), Call.Instance)]
        public static ConstructorInfo[] GetConstructors(Type type) { Probe.Reflected(type); return type.GetConstructors(); }

        [StandsInFor(typeof(MemberInfo), nameof(MemberInfo.GetCustomAttributes), Call.Instance)]
        public static object[] GetCustomAttributes(MemberInfo member, bool inherit)
        { Probe.Reflected(member.Module.Assembly); return member.GetCustomAttributes(inherit); }

        [StandsInFor(typeof(Assembly), nameof(Assembly.GetTypes), Call.Instance)]
        public static Type[] GetTypes(Assembly assembly) { Probe.Reflected(assembly); return assembly.GetTypes(); }

        [StandsInFor(typeof(Assembly), nameof(Assembly.GetExportedTypes), Call.Instance)]
        public static Type[] GetExportedTypes(Assembly assembly) { Probe.Reflected(assembly); return assembly.GetExportedTypes(); }
    }
}
