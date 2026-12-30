using System;
using System.Globalization;
using System.Runtime.InteropServices;

internal sealed class Counters : IDisposable
{
    const uint MoreData = 0x800007D2;
    const uint DoubleNoScale = 0x00000200 | 0x00001000;
    const double MB = 1000000.0;
    const ulong MiB = 1024 * 1024;

    [StructLayout(LayoutKind.Sequential)]
    struct Item
    {
        public IntPtr Name;
        public uint Status;
        public double Value;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct Memory
    {
        public uint Length, Load;
        public ulong TotalPhysical, FreePhysical, TotalPage, FreePage;
        public ulong TotalVirtual, FreeVirtual, FreeExtended;
    }

    [DllImport("kernel32.dll")]
    static extern bool GetSystemTimes(out ulong idle, out ulong kernel, out ulong user);
    [DllImport("kernel32.dll")]
    static extern bool GlobalMemoryStatusEx(ref Memory data);

    [DllImport("pdh.dll", ExactSpelling = true)]
    static extern uint PdhOpenQueryW(IntPtr source, UIntPtr context, out IntPtr query);
    [DllImport("pdh.dll", ExactSpelling = true, CharSet = CharSet.Unicode)]
    static extern uint PdhAddEnglishCounterW(IntPtr query, string path, UIntPtr context, out IntPtr counter);
    [DllImport("pdh.dll")]
    static extern uint PdhCollectQueryData(IntPtr query);
    [DllImport("pdh.dll", ExactSpelling = true)]
    static extern uint PdhGetFormattedCounterArrayW(IntPtr counter, uint format,
        ref uint bytes, out uint count, IntPtr items);
    [DllImport("pdh.dll")]
    static extern uint PdhCloseQuery(IntPtr query);

    readonly int pid;
    IntPtr query, engines, dedicated, shared;
    ulong previousIdle, previousTotal;
    bool primed, disposed;

    internal Counters(int pid)
    {
        this.pid = pid;
        try { Cpu(); } catch { }
        if (pid <= 0 || IntPtr.Size != 8) return;
        try
        {
            IntPtr handle;
            if (PdhOpenQueryW(IntPtr.Zero, UIntPtr.Zero, out handle) != 0) return;
            query = handle;
            engines = Add(@"\GPU Engine(*)\Utilization Percentage");
            dedicated = Add(@"\GPU Process Memory(*)\Dedicated Usage");
            shared = Add(@"\GPU Process Memory(*)\Shared Usage");
            PdhCollectQueryData(query);
        }
        catch { CloseQuery(); }
    }

    IntPtr Add(string path)
    {
        IntPtr handle;
        return PdhAddEnglishCounterW(query, path, UIntPtr.Zero, out handle) == 0 ? handle : IntPtr.Zero;
    }

    int Cpu()
    {
        ulong idle, kernel, user;
        if (!GetSystemTimes(out idle, out kernel, out user)) return -1;
        ulong total = kernel + user;
        int value = -1;
        if (primed && total > previousTotal && idle >= previousIdle)
        {
            ulong elapsed = total - previousTotal;
            ulong rest = idle - previousIdle;
            if (rest <= elapsed) value = (int)Math.Round(1000.0 * (elapsed - rest) / elapsed);
        }
        primed = true;
        previousIdle = idle;
        previousTotal = total;
        return value;
    }

    static bool Matches(IntPtr name, string prefix)
    {
        if (name == IntPtr.Zero) return false;
        for (int i = 0; i < prefix.Length; ++i)
        {
            char ch = (char)Marshal.ReadInt16(name, 2 * i);
            if (char.ToLowerInvariant(ch) != prefix[i]) return false;
        }
        return true;
    }

    static bool Is3D(IntPtr name)
    {
        string instance = Marshal.PtrToStringUni(name);
        int suffix = instance.LastIndexOf('#');
        if (suffix >= 0) instance = instance.Substring(0, suffix);
        return instance.EndsWith("_engtype_3D", StringComparison.OrdinalIgnoreCase);
    }

    static void Sample(IntPtr counter, int index, string prefix, int[] result)
    {
        if (counter == IntPtr.Zero) return;
        IntPtr buffer = IntPtr.Zero;
        try
        {
            int stride = Marshal.SizeOf(typeof(Item));
            for (int retry = 0; retry < 3; ++retry)
            {
                uint bytes = 0, count;
                if (PdhGetFormattedCounterArrayW(counter, DoubleNoScale, ref bytes, out count,
                    IntPtr.Zero) != MoreData || bytes == 0 || bytes > 16 * 1024 * 1024) return;
                int capacity = (int)bytes;
                buffer = Marshal.AllocHGlobal(capacity);
                uint status = PdhGetFormattedCounterArrayW(counter, DoubleNoScale, ref bytes,
                    out count, buffer);
                if (status == MoreData)
                {
                    Marshal.FreeHGlobal(buffer);
                    buffer = IntPtr.Zero;
                    continue;
                }
                if (status != 0 || count > capacity / stride) return;
                double memory = 0;
                bool found = false;
                for (int i = 0; i < count; ++i)
                {
                    var item = (Item)Marshal.PtrToStructure(IntPtr.Add(buffer, i * stride), typeof(Item));
                    if (item.Status > 1 || item.Value < 0 || double.IsNaN(item.Value)
                        || double.IsInfinity(item.Value) || !Matches(item.Name, prefix)) continue;
                    if (index == 0)
                    {
                        int load = (int)Math.Round(Math.Min(100.0, item.Value) * 10);
                        result[0] = Math.Max(result[0], load);
                        if (Is3D(item.Name)) result[1] = Math.Max(result[1], load);
                    }
                    else
                    {
                        memory += item.Value;
                        found = true;
                    }
                }
                if (found && memory / MB <= int.MaxValue) result[index] = (int)Math.Round(memory / MB);
                return;
            }
        }
        catch { }
        finally { if (buffer != IntPtr.Zero) Marshal.FreeHGlobal(buffer); }
    }

    internal int[] Take()
    {
        int[] values = { -1, -1, -1, -1, -1, -1 };
        if (disposed) return values;
        try { values[4] = Cpu(); } catch { }
        try
        {
            var data = new Memory { Length = (uint)Marshal.SizeOf(typeof(Memory)) };
            if (GlobalMemoryStatusEx(ref data) && data.FreePhysical / MiB <= int.MaxValue)
                values[5] = (int)(data.FreePhysical / MiB);
        }
        catch { }
        try
        {
            if (query != IntPtr.Zero && PdhCollectQueryData(query) == 0)
            {
                string prefix = "pid_" + pid.ToString(CultureInfo.InvariantCulture) + "_";
                Sample(engines, 0, prefix, values);
                Sample(dedicated, 2, prefix, values);
                Sample(shared, 3, prefix, values);
            }
        }
        catch { }
        return values;
    }

    void CloseQuery()
    {
        if (query == IntPtr.Zero) return;
        try { PdhCloseQuery(query); } catch { }
        query = IntPtr.Zero;
    }

    public void Dispose()
    {
        disposed = true;
        CloseQuery();
    }
}
