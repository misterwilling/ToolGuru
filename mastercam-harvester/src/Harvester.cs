// ToolGuru Mastercam harvester - Mastercam 2022 NET-Hook.
//
// READ-ONLY FOR PART FILES BY DESIGN. This file must never call any of:
//   FileManager.Save / SaveAs / SaveSome / SaveMCamDataToFile,
//   Entity.Commit / Delete, Operation.Regenerate / MarkDirty / Post.
// It opens each part file in a folder the user picks, reads what the API
// exposes, closes it without saving, and then checks the file on disk is
// byte-for-byte what it was. If a file has changed, the run stops.
//
// The only files it writes are its own, in "harvest_output" next to the DLL:
//   harvest.jsonl      one line of JSON per part file read (ToolGuru imports this)
//   harvest_index.txt  which files are done, so a later run skips them
//   harvest_usage.txt  which tools each file used, for planning the library below
//   library_plan.txt   what the library was last built to hold
//   harvest_log.txt    a step-by-step log
//   ToolGuru Mastercam Library.tooldb   one entry for each cutter (see "the tool library")
// It also deletes the setup-sheet data files that it asks Mastercam to write.
//
// Every Mastercam call here was proven by probe/HarvestProbe.cs (see docs/FEASIBILITY_REPORT.md).
// Written in C# 5 syntax so the in-box .NET Framework compiler can build it.

using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.ExceptionServices;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Xml;

using Mastercam.App;
using Mastercam.App.Types;
using Cnc.Tool.Interop;

using McTool = Mastercam.Database.Tool;
using McOperation = Mastercam.Database.Operation;
using McOpData = Mastercam.Database.OpData;
using McToolHolder = Mastercam.Database.ToolHolder;
using McGroup = Mastercam.Support.Group;
using McFileManager = Mastercam.IO.FileManager;
using McDialogs = Mastercam.IO.DialogManager;
using McSearch = Mastercam.Support.SearchManager;
using McGroups = Mastercam.Support.GroupManager;
using McMachineDefs = Mastercam.Support.MachineDefManager;
using McOpsManager = Mastercam.Operations.OperationsManager;
using McYesNo = Mastercam.IO.Types.DialogReturnType;

namespace MastercamHarvest
{
    /// <summary>Ordered key/value record that becomes one JSON object.</summary>
    internal sealed class Rec
    {
        public readonly List<KeyValuePair<string, object>> Items = new List<KeyValuePair<string, object>>();

        public void Set(string key, object value)
        {
            Items.Add(new KeyValuePair<string, object>(key, value));
        }

        /// <summary>Reads one value. A value that cannot be read is stored as null and counted.</summary>
        [HandleProcessCorruptedStateExceptions]
        public bool Read(string key, Func<object> reader)
        {
            try
            {
                Set(key, reader());
                return true;
            }
            catch (Exception ex)
            {
                Set(key, null);
                Harvest.NoteFailure(key, ex);
                return false;
            }
        }
    }

    /// <summary>Writes a value as JSON on one line.</summary>
    internal static class Json
    {
        public static string Line(object value)
        {
            StringBuilder sb = new StringBuilder();
            WriteValue(sb, value);
            return sb.ToString();
        }

        private static void WriteValue(StringBuilder sb, object v)
        {
            if (v == null) { sb.Append("null"); return; }
            if (v is string) { WriteString(sb, (string)v); return; }
            if (v is bool) { sb.Append((bool)v ? "true" : "false"); return; }
            if (v is double || v is float)
            {
                double d = Convert.ToDouble(v, CultureInfo.InvariantCulture);
                if (double.IsNaN(d) || double.IsInfinity(d)) { sb.Append("null"); return; }
                sb.Append(d.ToString("R", CultureInfo.InvariantCulture));
                return;
            }
            if (v is sbyte || v is byte || v is short || v is ushort || v is int || v is uint || v is long || v is ulong || v is decimal)
            {
                sb.Append(Convert.ToString(v, CultureInfo.InvariantCulture));
                return;
            }
            if (v is DateTime) { WriteString(sb, ((DateTime)v).ToString("yyyy-MM-ddTHH:mm:ss", CultureInfo.InvariantCulture)); return; }
            if (v is Enum) { WriteString(sb, v.ToString()); return; }
            if (v is Guid) { WriteString(sb, v.ToString()); return; }
            Rec rec = v as Rec;
            if (rec != null)
            {
                sb.Append('{');
                for (int i = 0; i < rec.Items.Count; i++)
                {
                    if (i > 0) sb.Append(',');
                    WriteString(sb, rec.Items[i].Key);
                    sb.Append(':');
                    WriteValue(sb, rec.Items[i].Value);
                }
                sb.Append('}');
                return;
            }
            IEnumerable list = v as IEnumerable;
            if (list != null)
            {
                bool any = false;
                sb.Append('[');
                foreach (object item in list)
                {
                    if (any) sb.Append(',');
                    any = true;
                    WriteValue(sb, item);
                }
                sb.Append(']');
                return;
            }
            WriteString(sb, v.ToString());
        }

        private static void WriteString(StringBuilder sb, string s)
        {
            sb.Append('"');
            foreach (char c in s)
            {
                switch (c)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (c < ' ' || c == (char)0x2028 || c == (char)0x2029) sb.Append("\\u" + ((int)c).ToString("x4", CultureInfo.InvariantCulture));
                        else sb.Append(c);
                        break;
                }
            }
            sb.Append('"');
        }
    }

    /// <summary>
    /// Watches for Mastercam pop-ups while part files are being read. Every one is written to
    /// the log with its wording, so nobody has to copy it down. The ones known to be harmless
    /// are answered so a long run does not sit waiting; any other is left for the person at
    /// the keyboard. It only ever presses a button on a pop-up; it changes no file.
    /// </summary>
    internal static class PopupWatcher
    {
        private delegate bool EnumProc(IntPtr hwnd, IntPtr lParam);

        [DllImport("user32.dll")]
        private static extern bool EnumWindows(EnumProc callback, IntPtr lParam);
        [DllImport("user32.dll")]
        private static extern bool EnumChildWindows(IntPtr parent, EnumProc callback, IntPtr lParam);
        [DllImport("user32.dll")]
        private static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint processId);
        [DllImport("user32.dll")]
        private static extern bool IsWindowVisible(IntPtr hwnd);
        [DllImport("user32.dll")]
        private static extern IntPtr GetParent(IntPtr hwnd);
        [DllImport("user32.dll")]
        private static extern int GetDlgCtrlID(IntPtr hwnd);
        [DllImport("user32.dll", EntryPoint = "GetWindowLongW")]
        private static extern int GetWindowLong(IntPtr hwnd, int index);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern int GetClassName(IntPtr hwnd, StringBuilder text, int max);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern IntPtr SendMessageTimeout(IntPtr hwnd, uint msg, IntPtr wParam, StringBuilder lParam, uint flags, uint timeoutMs, out IntPtr result);
        [DllImport("user32.dll", EntryPoint = "SendMessageTimeoutW")]
        private static extern IntPtr SendMessageTimeoutPtr(IntPtr hwnd, uint msg, IntPtr wParam, IntPtr lParam, uint flags, uint timeoutMs, out IntPtr result);
        [DllImport("user32.dll")]
        private static extern bool PostMessage(IntPtr hwnd, uint msg, IntPtr wParam, IntPtr lParam);

        // The list-view's own description of one cell, as Windows lays it out.
        [StructLayout(LayoutKind.Sequential)]
        private struct ListViewCell
        {
            public uint Mask;
            public int Item;
            public int SubItem;
            public uint State;
            public uint StateMask;
            public IntPtr Text;
            public int TextMax;
            public int Image;
            public IntPtr Param;
            public int Indent;
            public int GroupId;
            public uint Columns;
            public IntPtr ColumnList;
            public IntPtr ColumnFormats;
            public int Group;
        }

        private const uint WmGetText = 0x000D;
        private const uint WmCommand = 0x0111;
        private const uint SmtoAbortIfHung = 0x0002;
        private const string DialogClass = "#32770";
        private const string ErrorsTitle = "Errors or Warnings";
        private const int OtherWindowLimit = 40;
        private const int ItemLimit = 60;

        private static Thread _thread;
        private static volatile bool _stop;
        private static string _ownTitle = "";
        private static readonly HashSet<IntPtr> SeenDialogs = new HashSet<IntPtr>();
        private static readonly HashSet<IntPtr> WindowsAtStart = new HashSet<IntPtr>();
        private static readonly HashSet<string> OtherWindowsLogged = new HashSet<string>();
        private static readonly List<object> Found = new List<object>();
        private static bool _tickFailureLogged;

        /// <summary>The button to press on a pop-up, or null to leave it alone.</summary>
        public static string AnswerFor(string title, string wording, IList<string> buttons)
        {
            string w = ((title ?? "") + " " + (wording ?? "")).ToLowerInvariant();
            // Mastercam's list of what it noticed while opening a part, such as "The active level
            // (level N) is not visible!". It is only a notice: OK is its one button, so there is
            // nothing to decide. Whatever it lists is kept in the log and the results.
            if (string.Equals((title ?? "").Trim(), ErrorsTitle, StringComparison.OrdinalIgnoreCase) &&
                buttons != null && buttons.Count == 1 && string.Equals(buttons[0], "OK", StringComparison.OrdinalIgnoreCase)) return "OK";
            // The same notice when it comes on its own.
            if (w.Contains("active level") && w.Contains("is not visible")) return "OK";
            // "You have selected N ghosted operations... Include these operations in setup sheet?"
            // Either answer only affects the setup-sheet data, which is read and then deleted.
            if (w.Contains("ghosted operations")) return "Yes";
            return null;
        }

        public static void Start(string ownTitle)
        {
            Stop();
            _ownTitle = ownTitle ?? "";
            _stop = false;
            _tickFailureLogged = false;
            SeenDialogs.Clear();
            OtherWindowsLogged.Clear();
            WindowsAtStart.Clear();
            lock (Found) Found.Clear();
            foreach (IntPtr h in OwnVisibleWindows()) WindowsAtStart.Add(h);
            _thread = new Thread(Loop);
            _thread.IsBackground = true;
            _thread.Name = "ToolGuru pop-up watcher";
            _thread.Start();
        }

        public static void Stop()
        {
            _stop = true;
            Thread t = _thread;
            _thread = null;
            if (t != null) t.Join(5000);
        }

        /// <summary>The pop-ups seen since the last call, as records for the results file.</summary>
        public static List<object> Drain()
        {
            lock (Found)
            {
                List<object> copy = new List<object>(Found);
                Found.Clear();
                return copy;
            }
        }

        private static void Loop()
        {
            while (!_stop)
            {
                try { Tick(); }
                catch (Exception ex)
                {
                    if (!_tickFailureLogged) { _tickFailureLogged = true; Harvest.Log("pop-up watcher: " + ex.GetType().Name + ": " + ex.Message); }
                }
                Thread.Sleep(250);
            }
        }

        private static List<IntPtr> OwnVisibleWindows()
        {
            uint me = (uint)Process.GetCurrentProcess().Id;
            List<IntPtr> found = new List<IntPtr>();
            EnumWindows(delegate(IntPtr h, IntPtr l)
            {
                uint pid;
                GetWindowThreadProcessId(h, out pid);
                if (pid == me && IsWindowVisible(h)) found.Add(h);
                return true;
            }, IntPtr.Zero);
            return found;
        }

        private static string ClassOf(IntPtr hwnd)
        {
            StringBuilder sb = new StringBuilder(256);
            GetClassName(hwnd, sb, sb.Capacity);
            return sb.ToString();
        }

        private static string Tidy(string text)
        {
            return (text ?? "").Replace("\r", "").Replace("\n", " / ").Trim();
        }

        private static string TextOf(IntPtr hwnd)
        {
            StringBuilder sb = new StringBuilder(4096);
            IntPtr copied;
            SendMessageTimeout(hwnd, WmGetText, (IntPtr)sb.Capacity, sb, SmtoAbortIfHung, 500, out copied);
            return Tidy(sb.ToString());
        }

        /// <summary>Sends a message that answers with a number; -1 when the window did not answer.</summary>
        private static long Ask(IntPtr hwnd, uint msg, long wParam, IntPtr lParam)
        {
            IntPtr answer;
            IntPtr sent = SendMessageTimeoutPtr(hwnd, msg, (IntPtr)wParam, lParam, SmtoAbortIfHung, 500, out answer);
            return sent == IntPtr.Zero ? -1 : answer.ToInt64();
        }

        /// <summary>The lines of an ordinary Windows list box.</summary>
        public static List<string> ListBoxItems(IntPtr list)
        {
            List<string> items = new List<string>();
            int style = GetWindowLong(list, -16);
            bool drawnByOwner = (style & 0x30) != 0;
            bool keepsText = (style & 0x40) != 0;
            if (drawnByOwner && !keepsText) return items;   // such a list holds no text to read
            long count = Ask(list, 0x018B, 0, IntPtr.Zero);                 // LB_GETCOUNT
            for (int i = 0; i < count && i < ItemLimit; i++)
            {
                long length = Ask(list, 0x018A, i, IntPtr.Zero);            // LB_GETTEXTLEN
                if (length <= 0 || length > 4000) continue;
                StringBuilder sb = new StringBuilder((int)length + 2);
                IntPtr copied;
                SendMessageTimeout(list, 0x0189, (IntPtr)i, sb, SmtoAbortIfHung, 500, out copied);   // LB_GETTEXT
                string text = Tidy(sb.ToString());
                if (text.Length > 0) items.Add(text);
            }
            return items;
        }

        /// <summary>The rows of an ordinary Windows list view, columns joined by spaces.</summary>
        public static List<string> ListViewItems(IntPtr list)
        {
            List<string> items = new List<string>();
            long count = Ask(list, 0x1004, 0, IntPtr.Zero);                 // LVM_GETITEMCOUNT
            if (count <= 0) return items;
            long columns = 1;
            long header = Ask(list, 0x101F, 0, IntPtr.Zero);                // LVM_GETHEADER
            if (header > 0)
            {
                columns = Ask(new IntPtr(header), 0x1200, 0, IntPtr.Zero);  // HDM_GETITEMCOUNT
                if (columns < 1) columns = 1;
                if (columns > 8) columns = 8;
            }
            const int max = 1024;
            IntPtr buffer = Marshal.AllocHGlobal(max * 2);
            IntPtr cell = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(ListViewCell)));
            try
            {
                for (int row = 0; row < count && row < ItemLimit; row++)
                {
                    List<string> parts = new List<string>();
                    for (int column = 0; column < columns; column++)
                    {
                        Marshal.WriteInt16(buffer, 0);
                        ListViewCell c = new ListViewCell();
                        c.SubItem = column;
                        c.Text = buffer;
                        c.TextMax = max - 1;
                        Marshal.StructureToPtr(c, cell, false);
                        long length = Ask(list, 0x1073, row, cell);         // LVM_GETITEMTEXTW
                        if (length <= 0) continue;
                        // A list view may answer with its own text pointer instead of filling ours.
                        ListViewCell filled = (ListViewCell)Marshal.PtrToStructure(cell, typeof(ListViewCell));
                        string text = Tidy(Marshal.PtrToStringUni(filled.Text != IntPtr.Zero ? filled.Text : buffer));
                        if (text.Length > 0) parts.Add(text);
                    }
                    if (parts.Count > 0) items.Add(string.Join(" ", parts.ToArray()));
                }
            }
            finally
            {
                Marshal.FreeHGlobal(cell);
                Marshal.FreeHGlobal(buffer);
            }
            return items;
        }

        /// <summary>
        /// What Windows' accessibility layer can see in a pop-up: the way screen readers get at
        /// wording that is drawn rather than held as plain text. Given three seconds at most.
        /// </summary>
        public static List<string> ByAutomation(IntPtr dialog)
        {
            List<string> found = new List<string>();
            Thread reader = new Thread(delegate()
            {
                try { AutomationReader.Read(dialog, found); }
                catch (Exception ex) { Harvest.Log("pop-up watcher: could not read by automation: " + ex.GetType().Name + ": " + ex.Message); }
            });
            reader.IsBackground = true;
            reader.Start();
            if (!reader.Join(3000)) Harvest.Log("pop-up watcher: reading by automation took too long; went on without it");
            lock (found) return new List<string>(found);
        }

        private static void Tick()
        {
            List<IntPtr> windows = OwnVisibleWindows();
            List<IntPtr> dialogs = new List<IntPtr>();
            foreach (IntPtr h in windows)
            {
                if (WindowsAtStart.Contains(h)) continue;
                if (ClassOf(h) == DialogClass) { dialogs.Add(h); continue; }
                // Some Mastercam windows are not ordinary dialogs. Note each kind once, so there
                // is at least a trace of it.
                if (OtherWindowsLogged.Count >= OtherWindowLimit) continue;
                string what = ClassOf(h) + " [" + TextOf(h) + "]";
                if (OtherWindowsLogged.Add(what)) Harvest.Log("window appeared: " + what);
            }
            SeenDialogs.IntersectWith(dialogs);   // a closed pop-up's number can be used again
            foreach (IntPtr d in dialogs)
            {
                if (SeenDialogs.Add(d)) Handle(d);
            }
        }

        private static void Handle(IntPtr dialog)
        {
            string title = TextOf(dialog);
            if (title == _ownTitle) return;   // the harvester's own questions
            List<string> texts = new List<string>();
            List<string> madeOf = new List<string>();
            List<KeyValuePair<IntPtr, string>> buttons = new List<KeyValuePair<IntPtr, string>>();
            EnumChildWindows(dialog, delegate(IntPtr c, IntPtr l)
            {
                string kind = ClassOf(c);
                if (!madeOf.Contains(kind)) madeOf.Add(kind);
                string text = TextOf(c);
                if (kind == "Button")
                {
                    if (text.Length > 0) buttons.Add(new KeyValuePair<IntPtr, string>(c, text.Replace("&", "")));
                    return true;
                }
                if (text.Length > 0 && !texts.Contains(text)) texts.Add(text);
                List<string> lines = null;
                try
                {
                    if (kind.IndexOf("listbox", StringComparison.OrdinalIgnoreCase) >= 0) lines = ListBoxItems(c);
                    else if (kind.IndexOf("SysListView32", StringComparison.OrdinalIgnoreCase) >= 0) lines = ListViewItems(c);
                }
                catch (Exception ex) { Harvest.Log("pop-up watcher: could not read a " + kind + ": " + ex.Message); }
                if (lines != null) { foreach (string line in lines) { if (!texts.Contains(line)) texts.Add(line); } }
                return true;
            }, IntPtr.Zero);

            // A box with a progress bar is Mastercam working, not asking: it goes away by itself.
            if (madeOf.Contains("msctls_progress32"))
            {
                Harvest.Log("progress box [" + title + "] (not a pop-up)");
                return;
            }

            List<string> buttonNames = new List<string>();
            foreach (KeyValuePair<IntPtr, string> b in buttons) buttonNames.Add(b.Value);

            // Mastercam draws some of its boxes itself, so plain reading finds nothing in them.
            bool errorsBox = string.Equals(title.Trim(), ErrorsTitle, StringComparison.OrdinalIgnoreCase);
            if (texts.Count == 0 || errorsBox)
            {
                foreach (string line in ByAutomation(dialog))
                {
                    if (line == title || buttonNames.Contains(line) || texts.Contains(line)) continue;
                    texts.Add(line);
                }
            }

            string body = string.Join(" | ", texts.ToArray());
            string wanted = AnswerFor(title, body, buttonNames);
            string answered = null;
            if (wanted != null)
            {
                foreach (KeyValuePair<IntPtr, string> b in buttons)
                {
                    if (!string.Equals(b.Value, wanted, StringComparison.OrdinalIgnoreCase)) continue;
                    // What the button itself tells its parent when clicked.
                    int id = GetDlgCtrlID(b.Key) & 0xFFFF;
                    if (PostMessage(GetParent(b.Key), WmCommand, (IntPtr)id, b.Key)) answered = b.Value;
                    break;
                }
            }

            Harvest.Log("POP-UP [" + title + "] " + (body.Length > 0 ? body : "(wording could not be read)") +
                " | buttons: " + string.Join(", ", buttonNames.ToArray()) +
                " | made of: " + string.Join(", ", madeOf.ToArray()) +
                (answered != null ? " | answered '" + answered + "' automatically" : " | left for the person at the keyboard"));

            Rec r = new Rec();
            r.Set("title", title);
            r.Set("text", body);
            r.Set("buttons", new List<object>(buttonNames.ToArray()));
            r.Set("answered", answered);
            lock (Found) Found.Add(r);
        }
    }

    /// <summary>
    /// Kept apart so Windows' accessibility libraries are only loaded if a pop-up needs them.
    /// </summary>
    internal static class AutomationReader
    {
        [MethodImpl(MethodImplOptions.NoInlining)]
        public static void Read(IntPtr dialog, List<string> into)
        {
            System.Windows.Automation.AutomationElement root = System.Windows.Automation.AutomationElement.FromHandle(dialog);
            int budget = 300;
            Walk(root, into, 0, ref budget);
        }

        private static void Add(List<string> into, string text)
        {
            text = (text ?? "").Replace("\r", "").Replace("\n", " / ").Trim();
            // A task dialog names its icons; those are not part of what it says.
            if (text.Length == 0 || text == "MainInstructionIcon" || text == "ContentIcon" || text == "FootnoteIcon") return;
            lock (into) { if (!into.Contains(text)) into.Add(text); }
        }

        private static void Walk(System.Windows.Automation.AutomationElement parent, List<string> into, int depth, ref int budget)
        {
            System.Windows.Automation.TreeWalker walker = System.Windows.Automation.TreeWalker.RawViewWalker;
            for (System.Windows.Automation.AutomationElement child = walker.GetFirstChild(parent);
                 child != null && budget > 0;
                 child = walker.GetNextSibling(child))
            {
                budget--;
                System.Windows.Automation.ControlType kind = null;
                try { kind = child.Current.ControlType; } catch (Exception) { }
                // The title bar and scroll bars only hold "Close", "Line up" and the like.
                if (kind == System.Windows.Automation.ControlType.TitleBar ||
                    kind == System.Windows.Automation.ControlType.ScrollBar ||
                    kind == System.Windows.Automation.ControlType.Button) continue;
                try { Add(into, child.Current.Name); } catch (Exception) { }
                try
                {
                    object pattern;
                    if (child.TryGetCurrentPattern(System.Windows.Automation.ValuePattern.Pattern, out pattern))
                    {
                        Add(into, ((System.Windows.Automation.ValuePattern)pattern).Current.Value);
                    }
                    else if (child.TryGetCurrentPattern(System.Windows.Automation.TextPattern.Pattern, out pattern))
                    {
                        Add(into, ((System.Windows.Automation.TextPattern)pattern).DocumentRange.GetText(4000));
                    }
                }
                catch (Exception) { }
                if (depth < 6) Walk(child, into, depth + 1, ref budget);
            }
        }
    }

    /// <summary>
    /// Finds which items make something fail, when it failed for all of them together: each
    /// half is tried, and a half that fails is halved again. Nothing here touches Mastercam.
    /// </summary>
    internal static class Halving
    {
        /// <summary>
        /// `works` says whether a set of items succeeds. Returns the items that fail on their
        /// own. `tries` counts the calls made (the caller has already made some); once it
        /// reaches `maxTries` nothing more is tried and what is left is counted in `notTried`.
        /// </summary>
        public static List<T> Narrow<T>(List<T> items, Func<List<T>, bool> works, int maxTries, ref int tries, ref int notTried)
        {
            List<T> failing = new List<T>();
            Split(items, works, maxTries, ref tries, ref notTried, failing);
            return failing;
        }

        private static void Split<T>(List<T> items, Func<List<T>, bool> works, int maxTries, ref int tries, ref int notTried, List<T> failing)
        {
            int half = items.Count / 2;
            List<T>[] halves = { items.GetRange(0, half), items.GetRange(half, items.Count - half) };
            foreach (List<T> part in halves)
            {
                if (part.Count == 0) continue;
                if (tries >= maxTries) { notTried += part.Count; continue; }
                tries++;
                if (works(part)) continue;
                if (part.Count == 1) failing.Add(part[0]);
                else Split(part, works, maxTries, ref tries, ref notTried, failing);
            }
        }
    }

    /// <summary>One tool assembly as one part file used it.</summary>
    internal sealed class ToolUse
    {
        public string Path;
        public bool Available;      // the file is still on disk exactly as it was when read
        public long FileTicks;      // when the file was last saved
        public int Slot;
        public string CutterKey;    // the cutter's dimensions
        public string SetupKey;     // its holder and stickout
        public string Name = "";    // the tool's name, tidied for comparing
        public int Operations;
        public Dictionary<int, int> Numbers = new Dictionary<int, int>();   // tool number -> operations
    }

    /// <summary>One tool to write to the library.</summary>
    internal sealed class LibraryEntry
    {
        public string CutterKey;
        public string SetupKey;
        public bool HasNumber;
        public int Number;
        public int Operations;      // by the chosen cutter in the chosen holder and stickout
        public int Cutters;         // how many differently entered cutters it stands for
        public List<ToolUse> Sources = new List<ToolUse>();   // part files it can be copied from
        public bool Written;
    }

    /// <summary>One part file to reopen, and what to copy out of it.</summary>
    internal sealed class LibraryWork
    {
        public string Path;
        public List<KeyValuePair<LibraryEntry, int>> Copies = new List<KeyValuePair<LibraryEntry, int>>();   // entry, slot
    }

    /// <summary>
    /// Decides what goes in the tool library. Two tools are one entry when they have the same
    /// name OR the same dimensions. The entry written is the cutter, holder and stickout that
    /// most operations used, with the tool number most operations gave it. Nothing here
    /// touches Mastercam.
    /// </summary>
    internal static class LibraryPlan
    {
        public static string NormalName(string name)
        {
            return string.Join(" ", (name ?? "").Split(new char[] { ' ', '\t', '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries)).ToLowerInvariant();
        }

        // ---- the usage file: what each part file used, kept so the library can be planned
        //      without opening every file again. A file read again replaces its earlier block.

        public static string UsageBlock(string path, long size, long ticks, IEnumerable<ToolUse> uses)
        {
            StringBuilder sb = new StringBuilder();
            sb.Append("F\t").Append(size.ToString(CultureInfo.InvariantCulture)).Append('\t')
              .Append(ticks.ToString(CultureInfo.InvariantCulture)).Append('\t').Append(path).Append('\n');
            foreach (ToolUse u in uses)
            {
                List<string> numbers = new List<string>();
                foreach (KeyValuePair<int, int> kv in u.Numbers)
                {
                    numbers.Add(kv.Key.ToString(CultureInfo.InvariantCulture) + "=" + kv.Value.ToString(CultureInfo.InvariantCulture));
                }
                sb.Append("U\t").Append(u.Slot.ToString(CultureInfo.InvariantCulture)).Append('\t')
                  .Append(u.Operations.ToString(CultureInfo.InvariantCulture)).Append('\t')
                  .Append(string.Join(";", numbers.ToArray())).Append('\t')
                  .Append(u.CutterKey).Append('\t').Append(u.SetupKey).Append('\t').Append(u.Name).Append('\n');
            }
            return sb.ToString();
        }

        /// <summary>`fileState` gives a file's size and saved time as it is on disk now, or null when it is gone.</summary>
        public static List<ToolUse> ParseUsage(IEnumerable<string> lines, Func<string, long[]> fileState)
        {
            Dictionary<string, List<ToolUse>> blocks = new Dictionary<string, List<ToolUse>>();
            List<ToolUse> current = null;
            string path = null;
            long ticks = 0;
            bool available = false;
            foreach (string line in lines)
            {
                string[] p = line.Split('\t');
                if (p.Length >= 4 && p[0] == "F")
                {
                    path = p[3];
                    long size;
                    long.TryParse(p[1], NumberStyles.Integer, CultureInfo.InvariantCulture, out size);
                    long.TryParse(p[2], NumberStyles.Integer, CultureInfo.InvariantCulture, out ticks);
                    long[] now = fileState(path);
                    available = now != null && now.Length == 2 && now[0] == size && now[1] == ticks;
                    current = new List<ToolUse>();
                    blocks[path.ToLowerInvariant()] = current;
                }
                else if (p.Length >= 7 && p[0] == "U" && current != null)
                {
                    ToolUse u = new ToolUse();
                    u.Path = path;
                    u.Available = available;
                    u.FileTicks = ticks;
                    int.TryParse(p[1], NumberStyles.Integer, CultureInfo.InvariantCulture, out u.Slot);
                    int.TryParse(p[2], NumberStyles.Integer, CultureInfo.InvariantCulture, out u.Operations);
                    foreach (string pair in p[3].Split(new char[] { ';' }, StringSplitOptions.RemoveEmptyEntries))
                    {
                        string[] kv = pair.Split('=');
                        int number, count;
                        if (kv.Length == 2 && int.TryParse(kv[0], NumberStyles.Integer, CultureInfo.InvariantCulture, out number)
                            && int.TryParse(kv[1], NumberStyles.Integer, CultureInfo.InvariantCulture, out count)) u.Numbers[number] = count;
                    }
                    u.CutterKey = p[4];
                    u.SetupKey = p[5];
                    u.Name = p[6];
                    current.Add(u);
                }
            }
            List<ToolUse> all = new List<ToolUse>();
            foreach (List<ToolUse> block in blocks.Values) all.AddRange(block);
            return all;
        }

        // ---- the plan

        private static string Root(Dictionary<string, string> parent, string key)
        {
            while (parent[key] != key)
            {
                parent[key] = parent[parent[key]];
                key = parent[key];
            }
            return key;
        }

        private sealed class Variant
        {
            public string CutterKey;
            public string SetupKey;
            public int Operations;
            public HashSet<string> Files = new HashSet<string>();
            public long LatestTicks;
            public List<ToolUse> Sources = new List<ToolUse>();
        }

        /// <summary>
        /// One entry for each group of tools that share a name or their dimensions, in a fixed
        /// order. `unreachable` counts groups left out because no part file that holds them is
        /// still on disk as it was read.
        /// </summary>
        public static List<LibraryEntry> Build(List<ToolUse> uses, out int unreachable)
        {
            List<ToolUse> used = new List<ToolUse>();
            foreach (ToolUse u in uses) { if (u.Operations > 0 && !string.IsNullOrEmpty(u.CutterKey)) used.Add(u); }

            // Same dimensions is the same key already. Join the keys that share a name.
            Dictionary<string, string> parent = new Dictionary<string, string>();
            Dictionary<string, string> firstWithName = new Dictionary<string, string>();
            foreach (ToolUse u in used)
            {
                if (!parent.ContainsKey(u.CutterKey)) parent[u.CutterKey] = u.CutterKey;
                if (u.Name.Length == 0) continue;
                string first;
                if (!firstWithName.TryGetValue(u.Name, out first)) { firstWithName[u.Name] = u.CutterKey; continue; }
                string a = Root(parent, first), b = Root(parent, u.CutterKey);
                if (a == b) continue;
                // The smaller key becomes the root, so the grouping does not depend on file order.
                if (string.CompareOrdinal(a, b) < 0) parent[b] = a; else parent[a] = b;
            }

            Dictionary<string, List<ToolUse>> groups = new Dictionary<string, List<ToolUse>>();
            foreach (ToolUse u in used)
            {
                string root = Root(parent, u.CutterKey);
                List<ToolUse> g;
                if (!groups.TryGetValue(root, out g)) { g = new List<ToolUse>(); groups[root] = g; }
                g.Add(u);
            }

            List<LibraryEntry> entries = new List<LibraryEntry>();
            unreachable = 0;
            foreach (List<ToolUse> group in groups.Values)
            {
                Dictionary<string, Variant> variants = new Dictionary<string, Variant>();
                Dictionary<int, int> numbers = new Dictionary<int, int>();
                HashSet<string> cutters = new HashSet<string>();
                foreach (ToolUse u in group)
                {
                    cutters.Add(u.CutterKey);
                    string id = u.CutterKey + "\n" + u.SetupKey;
                    Variant v;
                    if (!variants.TryGetValue(id, out v))
                    {
                        v = new Variant();
                        v.CutterKey = u.CutterKey;
                        v.SetupKey = u.SetupKey;
                        variants[id] = v;
                    }
                    v.Operations += u.Operations;
                    v.Files.Add(u.Path.ToLowerInvariant());
                    if (u.FileTicks > v.LatestTicks) v.LatestTicks = u.FileTicks;
                    if (u.Available) v.Sources.Add(u);
                    foreach (KeyValuePair<int, int> kv in u.Numbers)
                    {
                        if (kv.Key < 0) continue;
                        int n;
                        numbers.TryGetValue(kv.Key, out n);
                        numbers[kv.Key] = n + kv.Value;
                    }
                }

                // Most operations; then most part files; then the most recently saved file.
                Variant best = null;
                foreach (Variant v in variants.Values)
                {
                    if (v.Sources.Count == 0) continue;   // nothing left to copy it from
                    if (best == null) { best = v; continue; }
                    int order = v.Operations.CompareTo(best.Operations);
                    if (order == 0) order = v.Files.Count.CompareTo(best.Files.Count);
                    if (order == 0) order = v.LatestTicks.CompareTo(best.LatestTicks);
                    if (order == 0) order = -string.CompareOrdinal(v.CutterKey + "\n" + v.SetupKey, best.CutterKey + "\n" + best.SetupKey);
                    if (order > 0) best = v;
                }
                if (best == null) { unreachable++; continue; }

                LibraryEntry e = new LibraryEntry();
                e.CutterKey = best.CutterKey;
                e.SetupKey = best.SetupKey;
                e.Operations = best.Operations;
                e.Cutters = cutters.Count;
                e.Sources = best.Sources;
                // The number most operations used; between equals, the lower number.
                int most = 0;
                foreach (KeyValuePair<int, int> kv in numbers)
                {
                    if (kv.Value > most || (kv.Value == most && e.HasNumber && kv.Key < e.Number))
                    {
                        most = kv.Value;
                        e.Number = kv.Key;
                        e.HasNumber = true;
                    }
                }
                entries.Add(e);
            }
            entries.Sort(delegate(LibraryEntry x, LibraryEntry y)
            {
                return string.CompareOrdinal(x.CutterKey + "\n" + x.SetupKey, y.CutterKey + "\n" + y.SetupKey);
            });
            return entries;
        }

        /// <summary>A short name for exactly this set of entries: when it has not changed, the library is up to date.</summary>
        public static string Signature(List<LibraryEntry> entries)
        {
            StringBuilder sb = new StringBuilder();
            foreach (LibraryEntry e in entries)
            {
                sb.Append(e.CutterKey).Append('\n').Append(e.SetupKey).Append('\n')
                  .Append(e.HasNumber ? e.Number.ToString(CultureInfo.InvariantCulture) : "").Append("\n\n");
            }
            using (SHA256 sha = SHA256.Create())
            {
                return entries.Count.ToString(CultureInfo.InvariantCulture) + ":" +
                    BitConverter.ToString(sha.ComputeHash(Encoding.UTF8.GetBytes(sb.ToString())), 0, 12).Replace("-", "").ToLowerInvariant();
            }
        }

        /// <summary>
        /// Which part files to reopen to copy every unwritten entry, opening as few as
        /// possible: each time, the file that holds the most entries still wanted. Files in
        /// `avoid` (ones that would not open or no longer matched) are not used.
        /// </summary>
        public static List<LibraryWork> ChooseFiles(List<LibraryEntry> entries, HashSet<string> avoid)
        {
            List<LibraryEntry> wanted = new List<LibraryEntry>();
            foreach (LibraryEntry e in entries) { if (!e.Written) wanted.Add(e); }
            List<LibraryWork> works = new List<LibraryWork>();
            while (wanted.Count > 0)
            {
                Dictionary<string, List<KeyValuePair<LibraryEntry, ToolUse>>> byFile = new Dictionary<string, List<KeyValuePair<LibraryEntry, ToolUse>>>();
                foreach (LibraryEntry e in wanted)
                {
                    HashSet<string> seen = new HashSet<string>();
                    foreach (ToolUse u in e.Sources)
                    {
                        string key = u.Path.ToLowerInvariant();
                        if (avoid.Contains(key) || !seen.Add(key)) continue;
                        List<KeyValuePair<LibraryEntry, ToolUse>> list;
                        if (!byFile.TryGetValue(key, out list)) { list = new List<KeyValuePair<LibraryEntry, ToolUse>>(); byFile[key] = list; }
                        list.Add(new KeyValuePair<LibraryEntry, ToolUse>(e, u));
                    }
                }
                string bestKey = null;
                foreach (KeyValuePair<string, List<KeyValuePair<LibraryEntry, ToolUse>>> kv in byFile)
                {
                    if (bestKey == null || kv.Value.Count > byFile[bestKey].Count ||
                        (kv.Value.Count == byFile[bestKey].Count && string.CompareOrdinal(kv.Key, bestKey) < 0)) bestKey = kv.Key;
                }
                if (bestKey == null) break;   // what is left cannot be copied from anywhere
                LibraryWork work = new LibraryWork();
                foreach (KeyValuePair<LibraryEntry, ToolUse> pair in byFile[bestKey])
                {
                    work.Path = pair.Value.Path;
                    work.Copies.Add(new KeyValuePair<LibraryEntry, int>(pair.Key, pair.Value.Slot));
                    wanted.Remove(pair.Key);
                }
                works.Add(work);
            }
            return works;
        }
    }

    internal static class Harvest
    {
        // Raise both together when a build reads something new: files read by an older
        // build are then read again instead of being skipped.
        public const string Version = "5";
        private const int ReadLevel = 5;
        private const string Title = "ToolGuru Mastercam harvester";
        private const string OutputDirName = "harvest_output";
        private const string DataName = "harvest.jsonl";
        private const string IndexName = "harvest_index.txt";
        private const string UsageName = "harvest_usage.txt";
        private const string PlanName = "library_plan.txt";
        private const string BuildingName = "library_being_built.tooldb";
        private const string RenumberTrialName = "trying_renumber.txt";
        private const string LogName = "harvest_log.txt";
        private const string MarkerName = "opening_now.txt";
        // Build 3 wrote "ToolGuru Mastercam Harvest.tooldb", one entry per cutter, holder and
        // stickout. That file is left alone; this is a new one.
        private const string LibraryName = "ToolGuru Mastercam Library.tooldb";
        // How many times Mastercam is asked for setup-sheet data for one part file. Each try
        // that fails is an error caught inside Mastercam, so the number is kept small.
        private const int SetupSheetTries = 24;
        // A first run is meant to be small; more than this asks before going on.
        private const int TrialLimit = 50;

        private const decimal MmPerInch = 25.4m;

        private static StreamWriter _log;
        private static Dictionary<string, int> _failures = new Dictionary<string, int>();
        // For the part file open now: tool assembly slot -> tool number -> operations using it.
        private static Dictionary<int, Dictionary<int, int>> _slotUse = new Dictionary<int, Dictionary<int, int>>();

        public static void NoteFailure(string key, Exception ex)
        {
            int n;
            _failures.TryGetValue(key, out n);
            _failures[key] = n + 1;
            if (n == 0) Log("  could not read '" + key + "': " + ex.GetType().Name + ": " + ex.Message);
        }

        private static readonly object LogLock = new object();

        // Also called from the pop-up watcher's thread.
        public static void Log(string line)
        {
            lock (LogLock)
            {
                if (_log == null) return;
                _log.WriteLine(DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss.fff", CultureInfo.InvariantCulture) + "  " + line);
            }
        }

        // ------------------------------------------------------------------ entry

        [HandleProcessCorruptedStateExceptions]
        public static void Run()
        {
            string baseDir = FindBaseDir();
            if (baseDir == null)
            {
                McDialogs.Error("Could not work out which folder this add-in was loaded from, so there is nowhere to write results. Nothing was opened.", Title);
                return;
            }
            string outDir = Path.Combine(baseDir, OutputDirName);

            string folder = PickFolder();
            if (folder == null) return;

            bool subfolders = McDialogs.YesNo(
                "Folder to harvest:\n\n" + folder + "\n\nAlso look in the folders inside it?",
                Title) == McYesNo.Yes;

            List<string> parts = FindPartFiles(folder, subfolders);
            if (parts.Count == 0)
            {
                McDialogs.OK("No Mastercam part files were found in:\n\n" + folder + "\n\nNothing was opened.", Title);
                return;
            }

            Directory.CreateDirectory(outDir);
            _failures = new Dictionary<string, int>();
            _log = new StreamWriter(Path.Combine(outDir, LogName), true, new UTF8Encoding(false));
            _log.AutoFlush = true;
            try
            {
                Log("==== harvester version " + Version + " started; folder " + folder + (subfolders ? " (with subfolders)" : ""));
                RunHarvest(outDir, folder, parts);
            }
            catch (Exception ex)
            {
                Log("FATAL: " + ex);
                McDialogs.Error("The harvester stopped early:\n\n" + ex.Message + "\n\nNo part file was saved. Details are in " + LogName + ".", Title);
            }
            finally
            {
                lock (LogLock)
                {
                    if (_log != null) { _log.Dispose(); _log = null; }
                }
            }
        }

        [HandleProcessCorruptedStateExceptions]
        private static void RunHarvest(string outDir, string folder, List<string> parts)
        {
            string dataPath = Path.Combine(outDir, DataName);
            string indexPath = Path.Combine(outDir, IndexName);
            string markerPath = Path.Combine(outDir, MarkerName);
            string usagePath = Path.Combine(outDir, UsageName);
            string planPath = Path.Combine(outDir, PlanName);
            string libraryPath = Path.Combine(outDir, LibraryName);

            // A marker left behind means Mastercam went down while that file was open.
            if (File.Exists(markerPath))
            {
                string crashed = File.ReadAllText(markerPath, Encoding.UTF8).Trim();
                if (crashed.Length > 0)
                {
                    Log("the last run never came back from: " + crashed + " - it will be skipped from now on");
                    Rec c = new Rec();
                    c.Set("harvester_version", Version);
                    c.Set("source", "mastercam");
                    c.Set("path", crashed);
                    c.Set("file_name", Path.GetFileName(crashed));
                    c.Set("status", "crashed");
                    c.Set("note", "Mastercam stopped while this file was open in an earlier run.");
                    File.AppendAllText(dataPath, Json.Line(c) + "\n", new UTF8Encoding(false));
                    AppendIndex(indexPath, "crashed", crashed);
                }
                File.Delete(markerPath);
            }

            Dictionary<string, string> done = ReadIndex(indexPath);
            List<string> todo = new List<string>();
            foreach (string p in parts)
            {
                string status;
                if (done.TryGetValue(IndexKey(p), out status) && IsDone(status)) continue;
                todo.Add(p);
            }
            int alreadyDone = parts.Count - todo.Count;

            // What the library should hold, going by what has been read so far.
            int standingUnreachable;
            List<LibraryEntry> standing = LibraryPlan.Build(ReadUses(usagePath), out standingUnreachable);
            bool libraryCurrent = LibraryIsCurrent(standing, libraryPath, planPath);

            if (todo.Count == 0 && libraryCurrent)
            {
                McDialogs.OK("All " + parts.Count + " part file(s) in that folder were harvested already and have not changed since, and the tool library is up to date.\n\nNothing was opened.", Title);
                return;
            }

            if (todo.Count > TrialLimit)
            {
                McYesNo limit = McDialogs.YesNo(
                    todo.Count + " part files are waiting to be read.\n\nRead only the first " + TrialLimit + " this time?\n\nYes = the first " + TrialLimit + ".  No = all " + todo.Count + ".",
                    Title);
                if (limit == McYesNo.Yes) todo.RemoveRange(TrialLimit, todo.Count - TrialLimit);
            }

            string what;
            if (todo.Count == 0)
            {
                what = "All " + parts.Count + " part file(s) in that folder were harvested already.\n\n" +
                    "The tool library is out of date and will be rebuilt: " + standing.Count + " tool(s), copied from " +
                    LibraryPlan.ChooseFiles(standing, new HashSet<string>()).Count + " part file(s).";
            }
            else
            {
                what = "Ready to read " + todo.Count + " part file(s) from:\n\n" + folder +
                    (alreadyDone > 0 ? "\n\n" + alreadyDone + " harvested earlier and unchanged will be skipped." : "") +
                    "\n\nAfterwards the tool library is rebuilt, which opens some part files a second time to copy tools out of them.";
            }
            McYesNo go = McDialogs.YesNo(
                what +
                "\n\nEach file is opened, read and closed WITHOUT saving, then checked to be unchanged on disk. The run stops if a file has changed." +
                "\n\nWhatever is open in Mastercam right now will be CLOSED WITHOUT SAVING." +
                "\n\nContinue?",
                Title);
            if (go != McYesNo.Yes) { Log("cancelled at the confirmation"); return; }

            Stopwatch total = Stopwatch.StartNew();
            int read = 0, notOpened = 0, tooNew = 0, operations = 0, popups = 0, popupsAnswered = 0;
            string changedFile = null;
            LibraryResult library = null;

            // Mastercam lists what it noticed while opening a part (an active level that is not
            // visible, for one) in an "Errors or Warnings" box and waits. Nothing in its settings
            // or its API turns that off, so the watcher records the box and presses its OK.
            PopupWatcher.Start(Title);
            try
            {
                foreach (string path in todo)
                {
                    Log("---- " + path);
                    File.WriteAllText(markerPath, path, new UTF8Encoding(false));
                    _failures = new Dictionary<string, int>();

                    Rec rec = new Rec();
                    rec.Set("harvester_version", Version);
                    rec.Set("source", "mastercam");
                    FileResult result = HarvestFile(path, rec);

                    Rec failures = new Rec();
                    foreach (KeyValuePair<string, int> kv in _failures) failures.Set(kv.Key, kv.Value);
                    rec.Set("fields_not_read", failures);

                    File.AppendAllText(dataPath, Json.Line(rec) + "\n", new UTF8Encoding(false));
                    if (result.Status == "ok")
                    {
                        // What this file used, for planning the library. It replaces what an
                        // earlier read of the same file recorded.
                        FileInfo info = new FileInfo(path);
                        File.AppendAllText(usagePath,
                            LibraryPlan.UsageBlock(path, info.Length, info.LastWriteTimeUtc.Ticks, result.Uses), new UTF8Encoding(false));
                    }
                    AppendIndex(indexPath, result.Status, path);
                    File.Delete(markerPath);

                    if (result.Status == "ok") { read++; operations += result.Operations; }
                    else if (result.Status == "newer_version") tooNew++;
                    else notOpened++;
                    popups += result.Popups;
                    popupsAnswered += result.PopupsAnswered;
                    Log("result " + result.Status + ", " + result.Operations + " operation(s), " + result.Uses.Count + " tool(s) in use");

                    if (result.Changed)
                    {
                        changedFile = path;
                        Log("STOPPING: this file changed on disk while it was open");
                        break;
                    }
                }

                if (changedFile == null)
                {
                    library = BuildLibrary(outDir, indexPath, usagePath, planPath, libraryPath, markerPath);
                    popups += library.Popups;
                    popupsAnswered += library.PopupsAnswered;
                    if (library.ChangedFile != null) changedFile = library.ChangedFile;
                }
            }
            finally
            {
                PopupWatcher.Stop();
            }

            total.Stop();
            Log("finished: " + read + " read, " + notOpened + " not opened, " + tooNew + " from a newer Mastercam, " +
                popups + " pop-up(s), " + popupsAnswered + " answered automatically, " + total.Elapsed.TotalSeconds.ToString("F1", CultureInfo.InvariantCulture) + " s");

            if (changedFile != null)
            {
                McDialogs.Error(
                    "STOPPED. This part file is not the same on disk as it was before it was opened:\n\n" + changedFile +
                    "\n\nThe harvester never saves, so something else changed it (Mastercam itself, or a sync program)." +
                    "\n\nCheck that file before running again. " + read + " file(s) were read before this one. The tool library was left as it was.",
                    Title);
                return;
            }

            McDialogs.OK(
                "Harvest finished. No part file was saved.\n\n" +
                read + " part file(s) read, " + operations + " operation(s).\n" +
                (notOpened > 0 ? notOpened + " could not be opened (they will be tried again next time).\n" : "") +
                (tooNew > 0 ? tooNew + " skipped: saved by a newer Mastercam than this one.\n" : "") +
                (popups > 0 ? popups + " pop-up(s) appeared, " + popupsAnswered + " answered automatically. Their wording is in " + LogName + ".\n" : "") +
                "\n" + LibrarySummary(library) + "\n\n" +
                "Time: " + Math.Round(total.Elapsed.TotalMinutes, 1).ToString(CultureInfo.InvariantCulture) + " minute(s).\n\n" +
                "Results are in:\n" + outDir,
                Title);
        }

        private static string LibrarySummary(LibraryResult library)
        {
            if (library == null) return "Tool library: not touched.";
            if (library.Note != null) return "Tool library: " + library.Note;
            if (library.Entries == 0) return "Tool library: nothing to put in it yet.";
            if (library.UpToDate) return "Tool library: already up to date, " + library.Entries + " tool(s).";
            string text = "Tool library rebuilt: " + library.Written + " tool(s), one for each cutter, copied from " + library.FilesOpened + " part file(s).";
            if (library.Written < library.Entries) text += "\n" + (library.Entries - library.Written) + " more could not be copied; see " + LogName + ".";
            if (library.NumberNotSet > 0) text += "\n" + library.NumberNotSet + " kept the tool number they had in their file: Mastercam would not renumber them.";
            if (library.Unreachable > 0) text += "\n" + library.Unreachable + " left out: the part files that held them have changed or gone.";
            return text + "\n(" + LibraryName + ")";
        }

        private static string PickFolder()
        {
            using (System.Windows.Forms.FolderBrowserDialog dialog = new System.Windows.Forms.FolderBrowserDialog())
            {
                dialog.Description = "Pick the folder of Mastercam part files to harvest. Files are only read, never saved.";
                dialog.ShowNewFolderButton = false;
                if (dialog.ShowDialog() != System.Windows.Forms.DialogResult.OK) return null;
                return string.IsNullOrEmpty(dialog.SelectedPath) ? null : dialog.SelectedPath;
            }
        }

        private static string FindBaseDir()
        {
            try
            {
                string loc = Assembly.GetExecutingAssembly().Location;
                if (!string.IsNullOrEmpty(loc)) return Path.GetDirectoryName(loc);
            }
            catch (Exception) { }
            try
            {
                string codeBase = Assembly.GetExecutingAssembly().CodeBase;
                if (!string.IsNullOrEmpty(codeBase)) return Path.GetDirectoryName(new Uri(codeBase).LocalPath);
            }
            catch (Exception) { }
            return null;
        }

        private static List<string> FindPartFiles(string folder, bool subfolders)
        {
            List<string> found = new List<string>();
            CollectPartFiles(folder, subfolders, found);
            found.Sort(StringComparer.OrdinalIgnoreCase);
            return found;
        }

        private static void CollectPartFiles(string folder, bool subfolders, List<string> found)
        {
            try
            {
                foreach (string path in Directory.GetFiles(folder))
                {
                    string ext = Path.GetExtension(path).ToLowerInvariant();
                    if (ext == ".mcam" || ext == ".emcam" || ext.StartsWith(".mcx", StringComparison.Ordinal)) found.Add(path);
                }
                if (!subfolders) return;
                foreach (string sub in Directory.GetDirectories(folder)) CollectPartFiles(sub, true, found);
            }
            catch (Exception ex)
            {
                // A folder that cannot be listed is passed over, not fatal.
                if (_log != null) Log("could not list " + folder + ": " + ex.Message);
            }
        }

        // ------------------------------------------------------------------ what is done already

        /// <summary>A file counts as the same file while its path, size and modified time are the same.</summary>
        private static string IndexKey(string path)
        {
            try
            {
                FileInfo info = new FileInfo(path);
                return info.Length.ToString(CultureInfo.InvariantCulture) + "|" + info.LastWriteTimeUtc.Ticks.ToString(CultureInfo.InvariantCulture) + "|" + path.ToLowerInvariant();
            }
            catch (Exception)
            {
                return "?|?|" + path.ToLowerInvariant();
            }
        }

        private static Dictionary<string, string> ReadIndex(string indexPath)
        {
            Dictionary<string, string> done = new Dictionary<string, string>();
            if (!File.Exists(indexPath)) return done;
            foreach (string line in File.ReadAllLines(indexPath, Encoding.UTF8))
            {
                int bar = line.IndexOf('|');
                if (bar <= 0) continue;
                done[line.Substring(bar + 1)] = line.Substring(0, bar);   // the latest line for a file wins
            }
            return done;
        }

        private static void AppendIndex(string indexPath, string status, string path)
        {
            File.AppendAllText(indexPath, status + "@" + ReadLevel.ToString(CultureInfo.InvariantCulture) + "|" + IndexKey(path) + "\n", new UTF8Encoding(false));
        }

        /// <summary>
        /// Whether a file with this index entry can be skipped. The entry is "status@level";
        /// the first build wrote the status alone, which counts as level 1.
        /// </summary>
        private static bool IsDone(string entry)
        {
            string status = entry;
            int level = 1;
            int at = entry.IndexOf('@');
            if (at >= 0)
            {
                status = entry.Substring(0, at);
                if (!int.TryParse(entry.Substring(at + 1), NumberStyles.Integer, CultureInfo.InvariantCulture, out level)) level = 1;
            }
            if (status == "not_opened") return false;   // tried again every run
            if (status == "crashed") return true;       // not worth taking Mastercam down again
            return level >= ReadLevel;                  // read by an older build: read again
        }

        private static string Sha256(string path)
        {
            using (SHA256 sha = SHA256.Create())
            using (FileStream fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
            {
                return BitConverter.ToString(sha.ComputeHash(fs)).Replace("-", "").ToLowerInvariant();
            }
        }

        // ------------------------------------------------------------------ one part file

        private sealed class FileResult
        {
            public string Status = "not_opened";
            public bool Changed;
            public int Operations;
            public List<ToolUse> Uses = new List<ToolUse>();
            public int Popups;
            public int PopupsAnswered;
        }

        private static int _runningVersion = -1;

        /// <summary>The major version of the Mastercam this is running in (24 for Mastercam 2022), or 0 if unknown.</summary>
        private static int RunningMastercamVersion()
        {
            if (_runningVersion >= 0) return _runningVersion;
            _runningVersion = 0;
            try
            {
                ProcessModule main = Process.GetCurrentProcess().MainModule;
                if (string.Equals(main.ModuleName, "Mastercam.exe", StringComparison.OrdinalIgnoreCase))
                {
                    _runningVersion = main.FileVersionInfo.FileMajorPart;
                }
            }
            catch (Exception) { }
            return _runningVersion;
        }

        [HandleProcessCorruptedStateExceptions]
        private static FileResult HarvestFile(string path, Rec f)
        {
            FileResult result = new FileResult();
            f.Set("path", path);
            f.Set("file_name", Path.GetFileName(path));
            f.Set("folder", Path.GetDirectoryName(path));
            f.Set("harvested_at", DateTime.Now);
            f.Read("size_bytes", delegate { return new FileInfo(path).Length; });
            f.Read("disk_modified", delegate { return File.GetLastWriteTime(path); });

            string hashBefore = null;
            DateTime timeBefore = DateTime.MinValue;
            f.Read("sha256", delegate
            {
                hashBefore = Sha256(path);
                timeBefore = File.GetLastWriteTimeUtc(path);
                return hashBefore;
            });
            if (hashBefore == null)
            {
                // Without a fingerprint there is no way to prove the file was left alone, so do not open it.
                f.Set("status", "not_opened");
                f.Set("note", "The file could not be read from disk, so it was not opened.");
                return result;
            }
            int fileVersion = 0;
            f.Read("mastercam_file_version", delegate
            {
                object v = McFileManager.MastercamFileVersion(path);
                fileVersion = Convert.ToInt32(v, CultureInfo.InvariantCulture);
                return v;
            });
            int running = RunningMastercamVersion();
            if (running > 0 && fileVersion > running)
            {
                // Mastercam cannot open a part saved by a later release, and trying costs a pop-up.
                Log("skipped: saved by a newer Mastercam (file version " + fileVersion + ", this Mastercam is " + running + ")");
                f.Set("status", "newer_version");
                f.Set("note", "Saved by a newer Mastercam than the one the harvester ran in, so it was not opened.");
                result.Status = "newer_version";
                return result;
            }

            Stopwatch sw = Stopwatch.StartNew();
            bool opened = false;
            Log("opening");
            f.Read("open_returned", delegate { opened = McFileManager.Open(path); return opened; });
            sw.Stop();
            f.Set("open_seconds", Math.Round(sw.Elapsed.TotalSeconds, 2));
            Log("open returned " + opened + " after " + sw.Elapsed.TotalSeconds.ToString("F1", CultureInfo.InvariantCulture) + " s");

            if (opened)
            {
                try
                {
                    ReadPart(f, result);
                    result.Status = "ok";
                }
                catch (Exception ex)
                {
                    Log("reading failed: " + ex);
                    f.Set("read_error", ex.GetType().Name + ": " + ex.Message);
                    result.Status = "read_failed";
                }
            }

            // Let go of the file (never saving), then prove it is what it was.
            Log("closing without saving (FileManager.New)");
            f.Read("closed_without_saving", delegate { return McFileManager.New(); });
            f.Read("unchanged_on_disk", delegate
            {
                bool same = Sha256(path) == hashBefore && File.GetLastWriteTimeUtc(path) == timeBefore;
                result.Changed = !same;
                return same;
            });
            List<object> seen = PopupWatcher.Drain();
            result.Popups = seen.Count;
            foreach (object p in seen)
            {
                foreach (KeyValuePair<string, object> kv in ((Rec)p).Items)
                {
                    if (kv.Key == "answered" && kv.Value != null) result.PopupsAnswered++;
                }
            }
            f.Set("popups", seen);
            f.Set("status", result.Status);
            return result;
        }

        [HandleProcessCorruptedStateExceptions]
        private static void ReadPart(Rec f, FileResult result)
        {
            _slotUse = new Dictionary<int, Dictionary<int, int>>();
            // Sizes and feeds are held in the part's unit, whatever unit a tool was defined in.
            bool partMetric = false;
            f.Read("part_is_metric", delegate { partMetric = Mastercam.IO.SettingsManager.Metric; return partMetric; });

            f.Read("history", delegate
            {
                DateTime oldest = DateTime.MaxValue;
                DateTime newest = DateTime.MinValue;
                int count = 0;
                IEnumerable<DateTime> history = McSearch.GetPartHistory();
                if (history != null)
                {
                    foreach (DateTime d in history)
                    {
                        count++;
                        if (d < oldest) oldest = d;
                        if (d > newest) newest = d;
                    }
                }
                Rec h = new Rec();
                h.Set("count", count);
                h.Set("oldest", count > 0 ? (object)oldest : null);
                h.Set("newest", count > 0 ? (object)newest : null);
                return h;
            });

            Dictionary<int, McGroup> groupsById = new Dictionary<int, McGroup>();
            f.Read("machine_groups", delegate { return ReadGroups(groupsById); });

            List<TlAssembly> assemblies = new List<TlAssembly>();
            TlMgr mgr = null;
            f.Read("tool_manager_reachable", delegate { mgr = TlServices.GetTlMgr(); return mgr != null; });
            if (mgr != null)
            {
                f.Read("tool_assembly_count", delegate
                {
                    List<TlAssembly> got = mgr.GetAssemblies();
                    if (got != null) assemblies.AddRange(got);
                    return assemblies.Count;
                });
            }

            Dictionary<int, Rec> opsById = new Dictionary<int, Rec>();
            HashSet<int> usedSlots = new HashSet<int>();
            List<object> opRecs = ReadOperations(groupsById, mgr, assemblies, opsById, usedSlots);
            result.Operations = opRecs.Count;

            f.Read("cycle_time_all_operations_seconds", delegate { return McOpsManager.CalcCycleTime(true); });

            // The full operation type names, when Mastercam will give them.
            f.Set("setup_sheet", ReadTypeNames(opsById));
            f.Set("operations", opRecs);

            List<object> asmRecs = new List<object>();
            foreach (TlAssembly a in assemblies)
            {
                Rec ar = DescribeAssembly(a);
                int slot = -1;
                try { slot = a.Slot; } catch (Exception) { }
                Dictionary<int, int> numbers;
                bool used = _slotUse.TryGetValue(slot, out numbers);
                ar.Set("used_by_an_operation", used);
                string cutter = null, setup = null;
                try { cutter = CutterKey(a, partMetric); setup = SetupKey(a, partMetric); }
                catch (Exception ex) { NoteFailure("library_keys", ex); }
                ar.Set("cutter_key", cutter);
                ar.Set("setup_key", setup);
                // Only tools an operation actually uses count towards the library.
                if (used && cutter != null && setup != null)
                {
                    ToolUse use = new ToolUse();
                    use.Slot = slot;
                    use.CutterKey = cutter;
                    use.SetupKey = setup;
                    try
                    {
                        TlToolMill tool = a.GetMillTool();
                        use.Name = LibraryPlan.NormalName(tool != null ? tool.Name : a.Name);
                    }
                    catch (Exception ex) { NoteFailure("library_name", ex); }
                    foreach (KeyValuePair<int, int> kv in numbers)
                    {
                        use.Numbers[kv.Key] = kv.Value;
                        use.Operations += kv.Value;
                    }
                    result.Uses.Add(use);
                }
                asmRecs.Add(ar);
            }
            f.Set("tool_assemblies", asmRecs);
        }

        private static object ReadGroups(Dictionary<int, McGroup> groupsById)
        {
            List<McGroup> all = new List<McGroup>();
            McGroups.GetAllGroups(all, false);
            List<object> machines = new List<object>();
            foreach (McGroup group in all)
            {
                McGroup g = group;
                if (g == null) continue;
                int id = -1;
                try { id = g.ID; } catch (Exception) { }
                if (id >= 0) groupsById[id] = g;
                bool isMachine = false;
                try { isMachine = g.IsMachineGroup(); } catch (Exception) { }
                if (!isMachine) continue;
                Rec r = new Rec();
                r.Set("id", id);
                r.Read("name", delegate { return g.Name; });
                r.Read("machine_name", delegate { return McGroups.GetMachineNameInGroup(g); });
                r.Read("machine_description", delegate { return McMachineDefs.GetMachineDescription(g); });
                machines.Add(r);
            }
            return machines;
        }

        private static McGroup MachineGroupOf(McGroup g)
        {
            int guard = 0;
            while (g != null && guard++ < 50)
            {
                if (g.IsMachineGroup()) return g;
                g = g.GetParentGroup();
            }
            return null;
        }

        // ------------------------------------------------------------------ operations

        [HandleProcessCorruptedStateExceptions]
        private static List<object> ReadOperations(Dictionary<int, McGroup> groupsById, TlMgr mgr, List<TlAssembly> assemblies,
                                                   Dictionary<int, Rec> opsById, HashSet<int> usedSlots)
        {
            List<object> opRecs = new List<object>();
            McOperation[] ops = null;
            try { ops = McSearch.GetOperations(); } catch (Exception ex) { NoteFailure("SearchManager.GetOperations", ex); }
            if (ops == null) return opRecs;
            for (int i = 0; i < ops.Length; i++)
            {
                McOperation op = ops[i];
                if (op == null) continue;
                int id = -1;
                try { id = op.GetOperationID(); } catch (Exception) { }
                Rec r = DescribeOperation(op, id, i + 1, groupsById, mgr, assemblies, usedSlots);
                opRecs.Add(r);
                if (id >= 0) opsById[id] = r;
            }
            return opRecs;
        }

        [HandleProcessCorruptedStateExceptions]
        private static Rec DescribeOperation(McOperation op, int id, int order, Dictionary<int, McGroup> groupsById, TlMgr mgr,
                                             List<TlAssembly> assemblies, HashSet<int> usedSlots)
        {
            Rec r = new Rec();
            r.Set("id", id);
            r.Set("order", order);
            r.Read("name", delegate { return op.Name; });
            r.Read("type", delegate { return op.Type.ToString(); });
            r.Read("type_number", delegate { return (int)op.Type; });
            int groupNumber = -1;
            try { groupNumber = op.GroupNumber; } catch (Exception) { }

            McOpData data = null;
            try { data = McSearch.GetOperationData(id); if (data != null && !data.IsValid) data = null; }
            catch (Exception ex) { NoteFailure("SearchManager.GetOperationData", ex); }
            if (data != null)
            {
                McOpData d = data;
                r.Read("comment", delegate { return d.Comment; });
                r.Read("is_transform", delegate { return d.TransformOp; });
                r.Read("is_spindle_css", delegate { return d.IsSpindleCSS; });
                r.Read("tool_plane", delegate { return d.ToolPlaneName; });
                r.Read("wcs", delegate { return d.WCSPlaneName; });
            }

            // Machine group: the id the operation data gives, else walk up from the operation's own group.
            McGroup machine = null;
            try
            {
                if (data != null) groupsById.TryGetValue(data.MachineGroupID, out machine);
                if (machine == null)
                {
                    McGroup own;
                    if (groupsById.TryGetValue(groupNumber, out own)) machine = MachineGroupOf(own);
                }
            }
            catch (Exception ex) { NoteFailure("machine_group", ex); }
            McGroup mg = machine;
            r.Read("machine_group_id", delegate { return mg == null ? (object)null : mg.ID; });
            r.Read("toolpath_group", delegate
            {
                McGroup own;
                return groupsById.TryGetValue(groupNumber, out own) ? (object)own.Name : null;
            });

            bool dirty = true;
            bool dirtyKnown = r.Read("out_of_date", delegate { dirty = op.Dirty; return dirty; });
            // False means the operation is ghosted: still in the program, but left out when posting.
            r.Read("posting", delegate { return op.Posting; });
            r.Read("spindle_speed", delegate { return op.SpindleSpeed; });
            r.Read("feed_rate", delegate { return op.FeedRate; });
            r.Read("plunge_rate", delegate { return op.PlungeRate; });
            r.Read("retract_rate", delegate { return op.RetractRate; });
            r.Read("nci_name", delegate { return op.NCIName; });

            // An out-of-date toolpath has no trustworthy time, and nothing is ever regenerated here.
            if (dirtyKnown && !dirty) r.Read("cycle_time_seconds", delegate { return op.CalcCycleTime(); });
            else r.Set("cycle_time_seconds", null);

            McTool tool = null;
            try { tool = op.OperationTool; } catch (Exception ex) { NoteFailure("Operation.OperationTool", ex); }
            int slot = -1;
            int toolNumber = -1;
            if (tool != null)
            {
                r.Set("tool", DescribeTool(tool));
                try { slot = tool.Slot; } catch (Exception) { }
                try { toolNumber = tool.Number; } catch (Exception) { }
            }
            else
            {
                r.Set("tool", null);
            }

            r.Read("holder", delegate
            {
                McToolHolder.Holder h = new McToolHolder.Holder();
                bool found = McToolHolder.GetMillHolderFromOperation(id, ref h);
                if (!found || h == null) return null;
                Rec hr = new Rec();
                hr.Set("name", h.HolderName);
                hr.Set("library_name", h.HolderLibName);
                hr.Set("overall_height", h.OverallHeight);
                hr.Set("max_diameter", h.MaxDiameter);
                List<object> segs = new List<object>();
                if (h.HolderSegments != null)
                {
                    foreach (McToolHolder.HolderSegment s in h.HolderSegments)
                    {
                        Rec sr = new Rec();
                        sr.Set("height", s.Height);
                        sr.Set("dia_lower", s.DiaLower);
                        sr.Set("dia_upper", s.DiaUpper);
                        segs.Add(sr);
                    }
                }
                hr.Set("segments", segs);
                return hr;
            });

            r.Set("assembly", MatchAssembly(mgr, assemblies, slot, toolNumber, data, usedSlots));
            return r;
        }

        private static Rec DescribeTool(McTool tool)
        {
            Rec t = new Rec();
            t.Read("type", delegate { return tool.ToolTypeID.ToString(); });
            t.Read("is_mill_tool", delegate { return tool.IsMillTool; });
            t.Read("is_drill_tool", delegate { return tool.IsDrillTool; });
            t.Read("name", delegate { return tool.Name; });
            t.Read("number", delegate { return tool.Number; });
            t.Read("slot", delegate { return tool.Slot; });
            t.Read("is_metric", delegate { return tool.IsMetric; });
            t.Read("diameter", delegate { return tool.Diameter; });
            t.Read("corner_radius", delegate { return tool.CornerRadius; });
            t.Read("radius_type", delegate { return tool.RadiusType.ToString(); });
            t.Read("flute_length", delegate { return tool.FluteLength; });
            t.Read("shoulder_length", delegate { return tool.ShoulderLength; });
            t.Read("length_as_set_in_holder", delegate { return tool.Length; });
            t.Read("shank_diameter", delegate { return tool.ShankDia; });
            t.Read("shoulder_diameter", delegate { return tool.ShoulderDia; });
            t.Read("taper_length", delegate { return tool.TaperLength; });
            t.Read("tip_diameter", delegate { return tool.MillToolAttributes.TipDia; });
            t.Read("flute_count", delegate { return tool.Flutes; });
            t.Read("tip_angle", delegate { return tool.TipAngle; });
            t.Read("threads", delegate { return tool.Threads; });
            t.Read("manufacturer_code", delegate { return tool.MfgToolCode; });
            t.Read("chuck_comment", delegate { return tool.Chuck; });
            t.Read("material_code", delegate { return tool.Material; });
            t.Read("material", delegate
            {
                int code = tool.Material;
                return Enum.IsDefined(typeof(McOpData.Materials), code) ? ((McOpData.Materials)code).ToString() : "unknown code " + code;
            });
            t.Read("tool_default_rpm", delegate { return tool.RPM; });
            t.Read("tool_default_feed", delegate { return tool.Feed; });
            t.Read("tool_default_plunge", delegate { return tool.PlungeFeed; });
            t.Read("coolant", delegate { return tool.Coolant.ToString(); });
            return t;
        }

        // ------------------------------------------------------------------ tool assemblies

        [HandleProcessCorruptedStateExceptions]
        private static Rec MatchAssembly(TlMgr mgr, List<TlAssembly> assemblies, int slot, int toolNumber, McOpData data, HashSet<int> usedSlots)
        {
            if (mgr == null || slot < 0) return null;
            TlAssembly hit = null;
            string how = null;

            foreach (TlAssembly a in assemblies)
            {
                int aSlot = -1;
                try { aSlot = a.Slot; } catch (Exception) { }
                if (aSlot == slot) { hit = a; how = "slot"; break; }
            }
            if (hit == null)
            {
                try
                {
                    TlAssembly found = new TlAssembly();
                    if (mgr.Find(slot, ref found) && found != null) { hit = found; how = "tool manager"; }
                }
                catch (Exception ex) { NoteFailure("TlMgr.Find", ex); }
            }
            if (hit == null && toolNumber >= 0)
            {
                int machineGroup = -1;
                try { if (data != null) machineGroup = data.MachineGroupID; } catch (Exception) { }
                foreach (TlAssembly a in assemblies)
                {
                    try
                    {
                        if (a.ToolNumber == toolNumber && (machineGroup < 0 || a.MachineGroup == machineGroup)) { hit = a; how = "tool number and machine group"; break; }
                    }
                    catch (Exception) { }
                }
            }
            if (hit == null) return null;

            TlAssembly asm = hit;
            Rec m = new Rec();
            m.Set("matched_by", how);
            int asmSlot = -1;
            m.Read("slot", delegate { asmSlot = asm.Slot; return asmSlot; });
            if (asmSlot >= 0)
            {
                usedSlots.Add(asmSlot);
                Dictionary<int, int> numbers;
                if (!_slotUse.TryGetValue(asmSlot, out numbers)) { numbers = new Dictionary<int, int>(); _slotUse[asmSlot] = numbers; }
                int count;
                numbers.TryGetValue(toolNumber, out count);
                numbers[toolNumber] = count + 1;
            }
            m.Read("id", delegate { return asm.GetID().ToString(); });
            m.Read("stickout", delegate { return asm.GetToolProjection(); });
            return m;
        }

        [HandleProcessCorruptedStateExceptions]
        private static Rec DescribeAssembly(TlAssembly a)
        {
            Rec r = new Rec();
            r.Read("name", delegate { return a.Name; });
            r.Read("slot", delegate { return a.Slot; });
            r.Read("id", delegate { return a.GetID().ToString(); });
            r.Read("tool_number", delegate { return a.ToolNumber; });
            r.Read("machine_group_id", delegate { return a.MachineGroup; });
            r.Read("is_metric", delegate { return a.IsMetric; });
            r.Read("stickout", delegate { return a.GetToolProjection(); });
            r.Read("stickout_mm", delegate { return a.GetStickout(true); });
            r.Read("gauge_length", delegate { return a.GetGaugeLength(); });
            r.Read("total_holder_length", delegate { return a.GetTotalHolderLength(); });

            bool hasHolder = false;
            r.Read("has_holder", delegate { hasHolder = a.HasMainHolder(); return hasHolder; });
            if (hasHolder)
            {
                r.Read("holder", delegate
                {
                    TlHolder h = a.MainHolder;
                    if (h == null) return null;
                    Rec hr = new Rec();
                    hr.Read("name", delegate { return h.Name; });
                    hr.Read("library_name", delegate { return h.LibraryName; });
                    hr.Read("is_default_holder", delegate { return h.IsDefaultHolder(); });
                    hr.Read("is_metric", delegate { return h.IsMetric; });
                    hr.Read("length", delegate { return h.GetLength(); });
                    hr.Read("gauge_length", delegate { return h.GaugeLength; });
                    hr.Read("gauge_diameter", delegate { return h.GaugeDiameter; });
                    hr.Read("catalog_id", delegate { return h.CatalogID; });
                    hr.Read("manufacturer", delegate { return h.HasManufacturer() ? h.Manufacturer.Name : null; });
                    hr.Read("segments", delegate
                    {
                        List<object> segs = new List<object>();
                        List<TlHolderSegment> got = h.GetSegments();
                        if (got != null)
                        {
                            foreach (TlHolderSegment s in got)
                            {
                                Rec sr = new Rec();
                                sr.Set("height", s.m_Height);
                                sr.Set("bottom_width", s.m_BottomWidth);
                                sr.Set("top_width", s.m_TopWidth);
                                segs.Add(sr);
                            }
                        }
                        return segs;
                    });
                    return hr;
                });
            }

            bool hasTool = false;
            r.Read("has_tool", delegate { hasTool = a.HasMainTool(); return hasTool; });
            if (hasTool)
            {
                r.Read("tool", delegate
                {
                    TlToolMill t = a.GetMillTool();
                    if (t == null) return null;
                    Rec tr = new Rec();
                    tr.Read("name", delegate { return t.Name; });
                    tr.Read("type", delegate { return t.GetMCToolType().ToString(); });
                    tr.Read("id", delegate { return t.GetID().ToString(); });
                    tr.Read("tool_number", delegate { return t.ToolNumber; });
                    tr.Read("is_metric", delegate { return t.IsMetric; });
                    tr.Read("manufacturer_code", delegate { return t.MfgToolCode; });
                    tr.Read("manufacturer", delegate { return t.HasManufacturer() ? t.Manufacturer.Name : null; });
                    tr.Read("catalog_id", delegate { return t.CatalogID; });
                    tr.Read("material", delegate { return t.HasToolMaterial() ? t.ToolMaterial.Name : null; });
                    tr.Read("diameter", delegate { return t.OverallDiameter; });
                    tr.Read("corner_radius", delegate { return t.GetCornerRadius(); });
                    tr.Read("flute_length", delegate { return t.CuttingDepth; });
                    tr.Read("shoulder_length", delegate { return t.ShoulderLength; });
                    tr.Read("overall_length", delegate { return t.OverallLength; });
                    tr.Read("true_physical_length", delegate { return t.TruePhysicalLength; });
                    tr.Read("is_adjusted_for_stickout", delegate { return t.IsAdjustedForStickout; });
                    tr.Read("shank_diameter", delegate { return t.ArborDiameter; });
                    tr.Read("shoulder_diameter", delegate { return t.ShoulderDiameter; });
                    tr.Read("neck_diameter", delegate { return t.NeckDiameter; });
                    tr.Read("taper_length", delegate { return t.TaperLength; });
                    tr.Read("flute_count", delegate { return t.FluteCount; });
                    tr.Read("helix_angle", delegate { return t.HelixAngle; });
                    TlToolDrill drill = t as TlToolDrill;
                    if (drill != null)
                    {
                        tr.Read("drill_tip_angle", delegate { return drill.TipAngle; });
                    }
                    TlToolEndmill endmill = t as TlToolEndmill;
                    if (endmill != null)
                    {
                        tr.Read("endmill_tip_diameter", delegate { return endmill.TipDiameter; });
                        tr.Read("endmill_taper_angle", delegate { return endmill.TaperAngle; });
                    }
                    return tr;
                });
            }
            return r;
        }

        // ------------------------------------------------------------------ operation type names
        //
        // The API gives an operation's type only as a number, and every 3D high-speed toolpath
        // shares one number. Mastercam's setup-sheet data has the full name. It covers only
        // SELECTED operations and stops with a pop-up when out-of-date or ghosted ones are
        // selected, so only the up-to-date ones with posting on are selected first. That selection is in memory only; nothing is saved.
        // It does not work on every program, so the names are a bonus, never relied on.

        private static readonly Regex LeadingNumber = new Regex(@"^\s*\d+\s*-\s*", RegexOptions.Compiled);

        [HandleProcessCorruptedStateExceptions]
        private static Rec ReadTypeNames(Dictionary<int, Rec> opsById)
        {
            Rec r = new Rec();
            int named = 0;
            try
            {
                List<McGroup> machineGroups = new List<McGroup>();
                McGroups.GetAllGroups(machineGroups, true);
                if (machineGroups.Count < 1) { r.Set("result", "no machine group"); r.Set("operations_named", 0); return r; }

                McOperation[] ops = McSearch.GetOperations();
                List<McOperation> clean = new List<McOperation>();
                if (ops != null)
                {
                    foreach (McOperation op in ops)
                    {
                        if (op == null) continue;
                        // Selecting a ghosted (posting off) operation makes Mastercam stop and ask
                        // "Include these operations in setup sheet?", so those are left out too.
                        bool usable = false;
                        try { usable = !op.Dirty && op.Posting; } catch (Exception ex) { NoteFailure("setup_sheet.posting", ex); }
                        if (usable) clean.Add(op);
                    }
                }
                if (clean.Count == 0) { r.Set("result", "no up-to-date operation with posting on"); r.Set("operations_named", 0); return r; }

                string shared = Mastercam.IO.SettingsManager.SharedDirectory;
                string template = "Setup Sheet (MILL).rpx";
                if (!string.IsNullOrEmpty(shared))
                {
                    // The full path works; a bare name only causes pop-ups.
                    template = Path.Combine(Path.Combine(Path.Combine(Path.Combine(shared, "common"), "reports"), "SST"), template);
                }
                if (!File.Exists(template)) { r.Set("result", "setup-sheet template not found"); r.Set("operations_named", 0); return r; }

                Stopwatch sw = Stopwatch.StartNew();
                string result = WriteSetupSheet(clean, machineGroups.Count, template, opsById, ref named);
                if (result.StartsWith("failed", StringComparison.Ordinal) && clean.Count > 1)
                {
                    // On some programs Mastercam fails on the whole sheet because of something in
                    // it. Asking for half at a time gets the names of the rest and finds what it
                    // is. Operations that share a tool are kept together: if a tool is the cause,
                    // all of them fall in the same half.
                    r.Set("first_try", result);
                    Log("setup sheet failed for the whole program (" + result + "); narrowing it down");
                    List<McOperation> byTool = new List<McOperation>(clean);
                    Dictionary<McOperation, int> slots = new Dictionary<McOperation, int>();
                    Dictionary<McOperation, int> places = new Dictionary<McOperation, int>();
                    for (int i = 0; i < clean.Count; i++)
                    {
                        int slot = -1;
                        try { McTool tool = clean[i].OperationTool; if (tool != null) slot = tool.Slot; } catch (Exception) { }
                        slots[clean[i]] = slot;
                        places[clean[i]] = i;
                    }
                    byTool.Sort(delegate(McOperation x, McOperation y)
                    {
                        int order = slots[x].CompareTo(slots[y]);
                        return order != 0 ? order : places[x].CompareTo(places[y]);
                    });
                    int tries = 1, notTried = 0;
                    int groupCount = machineGroups.Count;
                    List<McOperation> failing = Halving.Narrow(byTool, delegate(List<McOperation> part)
                    {
                        return !WriteSetupSheet(part, groupCount, template, opsById, ref named).StartsWith("failed", StringComparison.Ordinal);
                    }, SetupSheetTries, ref tries, ref notTried);
                    List<object> leftOut = new List<object>();
                    foreach (McOperation op in failing) leftOut.Add(DescribeLeftOut(op, opsById));
                    r.Set("tries", tries);
                    r.Set("operations_left_out", leftOut);
                    r.Set("operations_not_tried", notTried);
                    Log("setup sheet narrowed down in " + tries + " tries: " + named + " named, " + leftOut.Count + " operation(s) it fails on, " + notTried + " not tried");
                    if (named > 0) result = "ok, in parts";
                }
                sw.Stop();
                r.Set("seconds", Math.Round(sw.Elapsed.TotalSeconds, 2));
                r.Set("result", result);
            }
            catch (Exception ex)
            {
                NoteFailure("setup_sheet", ex);
                r.Set("result", "failed: " + ex.GetType().Name);
            }
            r.Set("operations_named", named);
            return r;
        }

        /// <summary>What an operation that the setup sheet fails on is: enough to see a pattern later.</summary>
        private static Rec DescribeLeftOut(McOperation op, Dictionary<int, Rec> opsById)
        {
            Rec culprit = new Rec();
            int id = -1;
            try { id = op.GetOperationID(); } catch (Exception) { }
            culprit.Set("id", id);
            Rec known;
            if (opsById.TryGetValue(id, out known))
            {
                foreach (KeyValuePair<string, object> kv in known.Items)
                {
                    if (kv.Key == "type" || kv.Key == "order") culprit.Set(kv.Key, kv.Value);
                    Rec tool = kv.Value as Rec;
                    if (kv.Key != "tool" || tool == null) continue;
                    foreach (KeyValuePair<string, object> field in tool.Items)
                    {
                        if (field.Key == "type") culprit.Set("tool_type", field.Value);
                        if (field.Key == "slot") culprit.Set("tool_slot", field.Value);
                    }
                }
            }
            Log("  setup sheet fails on operation " + id + " by itself");
            return culprit;
        }

        /// <summary>Asks Mastercam for the setup-sheet data of these operations and copies the type names out of it.</summary>
        [HandleProcessCorruptedStateExceptions]
        private static string WriteSetupSheet(List<McOperation> selection, int machineGroupCount, string template,
                                              Dictionary<int, Rec> opsById, ref int named)
        {
            List<string> xmlFiles = new List<string>();
            string result;
            try
            {
                McOpsManager.UnSelectAllOperations();
                McOpsManager.SelectOperations(selection.ToArray());

                List<string> dialogItems = new List<string>();
                for (int i = 0; i < 8; i++) dialogItems.Add("harvest");
                List<string> rpx = new List<string>();
                for (int i = 0; i < machineGroupCount; i++) rpx.Add(template);
                Stopwatch sw = Stopwatch.StartNew();
                bool ok = Mastercam.Support.ReportManager.RunSetupSheetNoDialog(
                    ref dialogItems, ref rpx,
                    false,  // anyImages
                    false,  // opImages
                    false,  // colors
                    0,      // opViewMode
                    false,  // useViewer
                    false,  // writePDF
                    ref xmlFiles,
                    true);  // writeAllXmlData
                sw.Stop();
                Log("setup sheet returned " + ok + " after " + sw.Elapsed.TotalSeconds.ToString("F1", CultureInfo.InvariantCulture) + " s, " + xmlFiles.Count + " file(s)");
                result = ok ? "ok" : "Mastercam would not write it for this program";
            }
            catch (Exception ex)
            {
                NoteFailure("setup_sheet", ex);
                result = "failed: " + ex.GetType().Name;
            }

            foreach (string xmlPath in xmlFiles)
            {
                if (string.IsNullOrEmpty(xmlPath) || !File.Exists(xmlPath)) continue;
                try
                {
                    XmlDocument doc = new XmlDocument();
                    doc.Load(xmlPath);
                    XmlNodeList nodes = doc.SelectNodes("//NCFILE/OPERATION");
                    if (nodes != null)
                    {
                        foreach (XmlNode node in nodes)
                        {
                            XmlNode idNode = node.SelectSingleNode("OPIDN");
                            XmlNode nameNode = node.SelectSingleNode("NAME");
                            if (idNode == null || nameNode == null) continue;
                            int id;
                            if (!int.TryParse(idNode.InnerText.Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out id)) continue;
                            Rec opRec;
                            if (!opsById.TryGetValue(id, out opRec)) continue;
                            string name = LeadingNumber.Replace(nameNode.InnerText, "").Trim();
                            if (name.Length == 0) continue;
                            opRec.Set("type_name", name);
                            named++;
                        }
                    }
                }
                catch (Exception ex) { NoteFailure("setup_sheet.read", ex); }
                // Mastercam never tidies these up; remove the one this run caused.
                try { File.Delete(xmlPath); } catch (Exception) { }
            }
            return result;
        }

        // ------------------------------------------------------------------ the tool library
        //
        // One entry for each cutter, where two tools are the same cutter when they have the
        // same name OR the same dimensions (LibraryPlan decides). The entry is written in the
        // holder and at the stickout most operations used, with the tool number most operations
        // gave it.
        //
        // That cannot be known until every file has been read, so the library is not built up
        // file by file. After the files are read it is planned from the usage file and, when
        // the plan has changed, rebuilt from nothing: the part files that hold the chosen tools
        // are opened again (never saved, checked unchanged) and each tool is copied across.
        // The only route that works is adding a whole tool assembly to an open library.

        private static double Mm(object value, bool metric)
        {
            // Decimal arithmetic, as ToolGuru does it: 0.1875 in is exactly 4.7625 mm and must
            // round the same way whether it was entered in inches or in millimetres.
            decimal d = Convert.ToDecimal(Convert.ToDouble(value, CultureInfo.InvariantCulture));
            return (double)Math.Round(metric ? d : d * MmPerInch, 3, MidpointRounding.AwayFromZero);
        }

        private static string Part(Func<object> read)
        {
            try
            {
                object v = read();
                if (v == null) return "";
                if (v is double) return ((double)v).ToString("0.###", CultureInfo.InvariantCulture);
                return Convert.ToString(v, CultureInfo.InvariantCulture).Replace('\t', ' ').Replace('\n', ' ').Replace('\r', ' ');
            }
            catch (Exception) { return "?"; }
        }

        /// <summary>
        /// The cutter's type, material and dimensions in millimetres. A tool's sizes are held in
        /// the part's own unit whatever unit the tool was defined in, so `partMetric` is the
        /// part's unit. The length is the whole tool, not the part below the holder.
        /// </summary>
        private static string CutterKey(TlAssembly a, bool partMetric)
        {
            if (!a.HasMainTool()) return null;
            TlToolMill t = a.GetMillTool();
            if (t == null) return null;
            List<string> parts = new List<string>();
            parts.Add(Part(delegate { return t.GetMCToolType().ToString(); }));
            parts.Add(Part(delegate { return t.HasToolMaterial() ? t.ToolMaterial.Name : ""; }).ToLowerInvariant());
            parts.Add(Part(delegate { return Mm(t.OverallDiameter, partMetric); }));
            parts.Add(Part(delegate { return Mm(t.GetCornerRadius(), partMetric); }));
            parts.Add(Part(delegate { return Mm(t.CuttingDepth, partMetric); }));
            parts.Add(Part(delegate { return Mm(t.ShoulderLength, partMetric); }));
            parts.Add(Part(delegate { return Mm(t.TruePhysicalLength, partMetric); }));
            parts.Add(Part(delegate { return Mm(t.ArborDiameter, partMetric); }));
            parts.Add(Part(delegate { return t.FluteCount; }));
            TlToolDrill drill = t as TlToolDrill;
            parts.Add(drill == null ? "" : Part(delegate { return Math.Round(Convert.ToDouble(drill.TipAngle, CultureInfo.InvariantCulture), 3); }));
            TlToolEndmill endmill = t as TlToolEndmill;
            parts.Add(endmill == null ? "" : Part(delegate { return Mm(endmill.TipDiameter, partMetric); }));
            parts.Add(endmill == null ? "" : Part(delegate { return Math.Round(Convert.ToDouble(endmill.TaperAngle, CultureInfo.InvariantCulture), 3); }));
            return string.Join("|", parts.ToArray());
        }

        /// <summary>The holder (its name and profile) and the stickout to the nearest half millimetre.</summary>
        private static string SetupKey(TlAssembly a, bool partMetric)
        {
            List<string> parts = new List<string>();
            if (a.HasMainHolder() && a.MainHolder != null)
            {
                TlHolder h = a.MainHolder;
                parts.Add(Part(delegate { return h.Name; }));
                StringBuilder profile = new StringBuilder();
                List<TlHolderSegment> segments = h.GetSegments();
                if (segments != null)
                {
                    foreach (TlHolderSegment s in segments)
                    {
                        profile.Append(Mm(s.m_Height, partMetric).ToString("0.###", CultureInfo.InvariantCulture)).Append('x')
                               .Append(Mm(s.m_BottomWidth, partMetric).ToString("0.###", CultureInfo.InvariantCulture)).Append('x')
                               .Append(Mm(s.m_TopWidth, partMetric).ToString("0.###", CultureInfo.InvariantCulture)).Append(';');
                    }
                }
                parts.Add(ShortHash(profile.ToString()));
            }
            else
            {
                parts.Add("(no holder)");
                parts.Add("");
            }
            double stickoutMm = Convert.ToDouble(a.GetStickout(true), CultureInfo.InvariantCulture);
            parts.Add((Math.Round(stickoutMm * 2, MidpointRounding.AwayFromZero) / 2).ToString("0.#", CultureInfo.InvariantCulture));
            return string.Join("|", parts.ToArray());
        }

        private static string ShortHash(string text)
        {
            using (SHA256 sha = SHA256.Create())
            {
                return BitConverter.ToString(sha.ComputeHash(Encoding.UTF8.GetBytes(text)), 0, 6).Replace("-", "").ToLowerInvariant();
            }
        }

        private sealed class LibraryResult
        {
            public bool UpToDate;
            public int Entries;
            public int Written;
            public int FilesOpened;
            public int Renumbered;
            public int NumberNotSet;
            public int Unreachable;
            public string ChangedFile;
            public string Note;
            public int Popups;
            public int PopupsAnswered;
        }

        private static void DeleteQuietly(string path)
        {
            try { if (File.Exists(path)) File.Delete(path); } catch (Exception) { }
        }

        /// <summary>What every part file read so far used, with whether each file is still as it was read.</summary>
        private static List<ToolUse> ReadUses(string usagePath)
        {
            if (!File.Exists(usagePath)) return new List<ToolUse>();
            return LibraryPlan.ParseUsage(File.ReadAllLines(usagePath, Encoding.UTF8), delegate(string path)
            {
                try
                {
                    FileInfo info = new FileInfo(path);
                    return info.Exists ? new long[] { info.Length, info.LastWriteTimeUtc.Ticks } : null;
                }
                catch (Exception) { return null; }
            });
        }

        private static bool LibraryIsCurrent(List<LibraryEntry> plan, string libraryPath, string planPath)
        {
            if (plan.Count == 0) return true;   // nothing to write
            try
            {
                return File.Exists(libraryPath) && File.Exists(planPath) &&
                    File.ReadAllText(planPath, Encoding.UTF8).Trim() == LibraryPlan.Signature(plan);
            }
            catch (Exception) { return false; }
        }

        [HandleProcessCorruptedStateExceptions]
        private static LibraryResult BuildLibrary(string outDir, string indexPath, string usagePath, string planPath,
                                                  string libraryPath, string markerPath)
        {
            LibraryResult r = new LibraryResult();
            List<LibraryEntry> plan = LibraryPlan.Build(ReadUses(usagePath), out r.Unreachable);
            r.Entries = plan.Count;
            if (plan.Count == 0) return r;
            if (LibraryIsCurrent(plan, libraryPath, planPath))
            {
                r.UpToDate = true;
                Log("the tool library is up to date: " + plan.Count + " tool(s)");
                return r;
            }

            // Renumbering copies a tool before changing its number. If an earlier run died
            // while trying that, do without it rather than die again.
            string tryingPath = Path.Combine(outDir, RenumberTrialName);
            bool renumber = !File.Exists(tryingPath);
            if (!renumber) Log("renumbering is off: an earlier run stopped while trying it (delete " + RenumberTrialName + " to try again)");

            string building = Path.Combine(outDir, BuildingName);
            DeleteQuietly(building);
            DeleteQuietly(building + "bak");
            bool created = false;
            try { created = ToolLibrarySystem.CreateNewLibrary(building); }
            catch (Exception ex) { Log("could not create the library: " + ex); }
            if (!created)
            {
                r.Note = "Mastercam would not create the library file, so it was left as it was.";
                return r;
            }
            Log("rebuilding the tool library: " + plan.Count + " tool(s), " + r.Unreachable + " out of reach");

            // A part file that took Mastercam down is never opened again.
            HashSet<string> avoid = new HashSet<string>();
            foreach (KeyValuePair<string, string> entry in ReadIndex(indexPath))
            {
                if (!entry.Value.StartsWith("crashed", StringComparison.Ordinal)) continue;
                string[] key = entry.Key.Split(new char[] { '|' }, 3);
                if (key.Length == 3) avoid.Add(key[2]);
            }

            while (r.ChangedFile == null)
            {
                List<LibraryWork> works = LibraryPlan.ChooseFiles(plan, avoid);
                if (works.Count == 0) break;
                foreach (LibraryWork work in works)
                {
                    avoid.Add(work.Path.ToLowerInvariant());   // each file is opened once at most
                    CopyFrom(work, building, markerPath, tryingPath, renumber, r);
                    if (r.ChangedFile != null) break;
                }
            }

            foreach (LibraryEntry e in plan) { if (e.Written) r.Written++; }
            DeleteQuietly(building + "bak");   // Mastercam leaves a backup beside every library it opens
            if (r.ChangedFile != null || r.Written == 0)
            {
                DeleteQuietly(building);
                if (r.ChangedFile == null) r.Note = "no tool could be copied, so it was left as it was. See " + LogName + ".";
                return r;
            }
            try
            {
                if (File.Exists(libraryPath)) File.Delete(libraryPath);
                File.Move(building, libraryPath);
            }
            catch (Exception ex)
            {
                Log("could not put the new library in place: " + ex.Message);
                r.Note = "the new library could not replace the old one (is it open in the Tool Manager?). It is in " + BuildingName + ".";
                return r;
            }
            // Remember the plan only when all of it was written, so a short library is tried again.
            if (r.Written == plan.Count) File.WriteAllText(planPath, LibraryPlan.Signature(plan), new UTF8Encoding(false));
            else DeleteQuietly(planPath);
            Log("tool library written: " + r.Written + " of " + plan.Count + " tool(s) from " + r.FilesOpened + " file(s); " +
                r.Renumbered + " renumbered, " + r.NumberNotSet + " kept their own number");
            return r;
        }

        /// <summary>Opens one part file, copies the wanted tools out of it, and closes it without saving.</summary>
        [HandleProcessCorruptedStateExceptions]
        private static void CopyFrom(LibraryWork work, string building, string markerPath, string tryingPath,
                                     bool renumber, LibraryResult r)
        {
            string path = work.Path;
            Log("---- for the library: " + path);
            string hashBefore;
            DateTime timeBefore;
            try
            {
                hashBefore = Sha256(path);
                timeBefore = File.GetLastWriteTimeUtc(path);
            }
            catch (Exception ex)
            {
                // Without a fingerprint there is no way to prove the file was left alone, so do not open it.
                Log("  could not be read from disk, so it was not opened: " + ex.Message);
                return;
            }

            File.WriteAllText(markerPath, path, new UTF8Encoding(false));
            bool opened = false;
            try { opened = McFileManager.Open(path); }
            catch (Exception ex) { Log("  opening failed: " + ex.Message); }
            r.FilesOpened++;
            if (opened)
            {
                try { CopyAssemblies(work, building, tryingPath, renumber, r); }
                catch (Exception ex) { Log("  copying failed: " + ex); }
            }
            else
            {
                Log("  would not open");
            }

            // Let go of the file (never saving), then prove it is what it was.
            try { McFileManager.New(); }
            catch (Exception ex) { Log("  closing failed: " + ex.Message); }
            bool same = false;
            try { same = Sha256(path) == hashBefore && File.GetLastWriteTimeUtc(path) == timeBefore; }
            catch (Exception ex) { Log("  could not be checked afterwards: " + ex.Message); }
            File.Delete(markerPath);
            if (!same)
            {
                r.ChangedFile = path;
                Log("STOPPING: this file changed on disk while it was open");
            }

            foreach (object p in PopupWatcher.Drain())
            {
                r.Popups++;
                foreach (KeyValuePair<string, object> kv in ((Rec)p).Items)
                {
                    if (kv.Key == "answered" && kv.Value != null) r.PopupsAnswered++;
                }
            }
        }

        [HandleProcessCorruptedStateExceptions]
        private static void CopyAssemblies(LibraryWork work, string building, string tryingPath, bool renumber, LibraryResult r)
        {
            TlMgr mgr = TlServices.GetTlMgr();
            List<TlAssembly> assemblies = mgr == null ? null : mgr.GetAssemblies();
            if (assemblies == null) { Log("  its tools could not be reached"); return; }
            bool partMetric = Mastercam.IO.SettingsManager.Metric;

            ToolLibrarySystem lib = new ToolLibrarySystem();
            if (!lib.OpenLibrary(building, false)) { Log("  the library could not be opened"); return; }
            try
            {
                foreach (KeyValuePair<LibraryEntry, int> copy in work.Copies)
                {
                    LibraryEntry entry = copy.Key;
                    TlAssembly found = null;
                    foreach (TlAssembly a in assemblies)
                    {
                        int slot = -1;
                        try { slot = a.Slot; } catch (Exception) { }
                        if (slot == copy.Value) { found = a; break; }
                    }
                    if (found == null) { Log("  slot " + copy.Value + " is no longer there"); continue; }

                    // Copy only what was read before: the same cutter in the same holder.
                    string cutter = null, setup = null;
                    try { cutter = CutterKey(found, partMetric); setup = SetupKey(found, partMetric); }
                    catch (Exception ex) { Log("  slot " + copy.Value + " could not be read: " + ex.Message); }
                    if (cutter != entry.CutterKey || setup != entry.SetupKey)
                    {
                        Log("  slot " + copy.Value + " is not the tool that was read before; passed over");
                        continue;
                    }

                    int current = -1;
                    try { current = found.ToolNumber; } catch (Exception) { }
                    bool wantsNumber = entry.HasNumber && current != entry.Number;
                    bool added = false;
                    if (wantsNumber && renumber)
                    {
                        // The number is changed on a copy, so the open part is never altered.
                        try
                        {
                            File.WriteAllText(tryingPath, "A run was trying to renumber a copied tool when this was written.", new UTF8Encoding(false));
                            TlAssembly renumbered = found.Clone();
                            Renumber(renumbered, entry.Number);
                            added = lib.Add((TlObject)renumbered);
                            File.Delete(tryingPath);
                            if (added) r.Renumbered++;
                            else Log("  slot " + copy.Value + ": the renumbered copy was refused; adding the tool with its own number");
                        }
                        catch (Exception ex)
                        {
                            DeleteQuietly(tryingPath);
                            Log("  slot " + copy.Value + ": renumbering failed (" + ex.GetType().Name + ": " + ex.Message + "); adding the tool with its own number");
                        }
                    }
                    if (!added)
                    {
                        try { added = lib.Add((TlObject)found); }
                        catch (Exception ex) { Log("  slot " + copy.Value + ": adding failed (" + ex.GetType().Name + ": " + ex.Message + ")"); }
                        if (added && wantsNumber) r.NumberNotSet++;
                    }
                    if (added)
                    {
                        entry.Written = true;
                        Log("  copied slot " + copy.Value + (wantsNumber ? " (T" + current + " -> T" + entry.Number + ")" : ""));
                    }
                    else
                    {
                        Log("  slot " + copy.Value + ": Mastercam refused the tool");
                    }
                }
            }
            finally
            {
                lib.CloseLibrary();
            }
        }

        /// <summary>
        /// Gives a copied tool its number. Offsets that were the same as the old number follow
        /// it to the new one; offsets that had been set apart are left as they are.
        /// </summary>
        private static void Renumber(TlAssembly a, int number)
        {
            int old = a.ToolNumber;
            a.ToolNumber = number;
            if (a.LengthOffsetNum == old) a.LengthOffsetNum = number;
            if (a.DiameterOffsetNum == old) a.DiameterOffsetNum = number;
            TlToolMill t = a.GetMillTool();
            if (t == null) return;
            int toolOld = t.ToolNumber;
            t.ToolNumber = number;
            if (t.LengthOffsetNum == toolOld) t.LengthOffsetNum = number;
            if (t.DiameterOffsetNum == toolOld) t.DiameterOffsetNum = number;
        }
    }

    /// <summary>The class Mastercam looks for when the DLL is chosen in Run Add-In.</summary>
    public class ToolGuruHarvester : NetHook3App
    {
        public override MCamReturn Run(int param)
        {
            Harvest.Run();
            return MCamReturn.NoErrors;
        }
    }
}
