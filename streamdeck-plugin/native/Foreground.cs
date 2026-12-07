using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

internal static class Foreground
{
    private delegate void WinEventProc(IntPtr hook, uint evt, IntPtr window,
        int objectId, int childId, uint eventThread, uint time);
    private static readonly WinEventProc Callback = OnForeground;
    private static readonly object OutputLock = new object();
    private static uint threadId;

    [StructLayout(LayoutKind.Sequential)]
    private struct Message
    {
        public IntPtr Window;
        public uint Id;
        public UIntPtr WParam;
        public IntPtr LParam;
        public uint Time;
        public int X;
        public int Y;
        public uint Private;
    }

    [DllImport("user32.dll", SetLastError = true)]
    private static extern IntPtr SetWinEventHook(uint min, uint max, IntPtr module,
        WinEventProc callback, uint process, uint thread, uint flags);
    [DllImport("user32.dll")]
    private static extern bool UnhookWinEvent(IntPtr hook);
    [DllImport("user32.dll")]
    private static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")]
    private static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
    [DllImport("user32.dll")]
    private static extern int GetMessage(out Message message, IntPtr window, uint min, uint max);
    [DllImport("user32.dll")]
    private static extern bool PeekMessage(out Message message, IntPtr window, uint min, uint max, uint remove);
    [DllImport("user32.dll")]
    private static extern bool TranslateMessage(ref Message message);
    [DllImport("user32.dll")]
    private static extern IntPtr DispatchMessage(ref Message message);
    [DllImport("user32.dll")]
    private static extern bool PostThreadMessage(uint thread, uint message, UIntPtr wParam, IntPtr lParam);
    [DllImport("kernel32.dll")]
    private static extern uint GetCurrentThreadId();

    private static void Write(string line)
    {
        lock (OutputLock)
        {
            try { Console.WriteLine(line); Console.Out.Flush(); }
            catch (IOException) { PostThreadMessage(threadId, 0x0012, UIntPtr.Zero, IntPtr.Zero); }
        }
    }

    private static void Report(string prefix)
    {
        bool fusion = false;
        try
        {
            uint pid;
            IntPtr window = GetForegroundWindow();
            if (window != IntPtr.Zero && GetWindowThreadProcessId(window, out pid) != 0 && pid != 0)
            {
                using (Process process = Process.GetProcessById((int)pid))
                    fusion = String.Equals(process.ProcessName, "Fusion360", StringComparison.OrdinalIgnoreCase);
            }
        }
        catch (ArgumentException error) { Write("error\t" + error.Message.Replace('\n', ' ').Replace('\r', ' ')); }
        catch (Win32Exception error) { Write("error\t" + error.Message.Replace('\n', ' ').Replace('\r', ' ')); }
        catch (InvalidOperationException error) { Write("error\t" + error.Message.Replace('\n', ' ').Replace('\r', ' ')); }
        Write(prefix + "\t" + (fusion ? "1" : "0"));
    }

    private static void OnForeground(IntPtr hook, uint evt, IntPtr window,
        int objectId, int childId, uint eventThread, uint time)
    {
        Report("focus");
    }

    private static void ReadCommands()
    {
        string line;
        while ((line = Console.ReadLine()) != null)
        {
            int id;
            if (line.StartsWith("check\t", StringComparison.Ordinal) &&
                Int32.TryParse(line.Substring(6), out id) && id > 0)
                Report("check\t" + id);
            else Write("error\tInvalid foreground check request");
        }
        PostThreadMessage(threadId, 0x0012, UIntPtr.Zero, IntPtr.Zero);
    }

    private static int Main()
    {
        threadId = GetCurrentThreadId();
        Message queued;
        PeekMessage(out queued, IntPtr.Zero, 0, 0, 0);
        IntPtr hook = SetWinEventHook(3, 3, IntPtr.Zero, Callback, 0, 0, 0);
        if (hook == IntPtr.Zero) { Console.Error.WriteLine("Cannot register foreground hook: " + Marshal.GetLastWin32Error()); return 1; }
        try
        {
            Report("focus");
            Thread reader = new Thread(ReadCommands);
            reader.IsBackground = true;
            reader.Start();
            Message message;
            int result;
            while ((result = GetMessage(out message, IntPtr.Zero, 0, 0)) > 0)
            {
                TranslateMessage(ref message);
                DispatchMessage(ref message);
            }
            if (result < 0) { Console.Error.WriteLine("Foreground message loop failed"); return 1; }
            return 0;
        }
        finally
        {
            if (!UnhookWinEvent(hook)) Console.Error.WriteLine("Could not remove foreground hook");
            GC.KeepAlive(Callback);
        }
    }
}
