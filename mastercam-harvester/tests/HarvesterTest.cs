// Checks every part of the harvester that does not need Mastercam running:
// the JSON it writes, the bookkeeping that decides which files are done, which
// tools go in the library, the narrowing-down of a failing setup sheet, and the
// pop-up watcher (against real Windows message boxes, which flash up briefly).
//
// It is compiled together with src\Harvester.cs by run_tests.cmd. Mastercam's
// own DLLs are needed to compile, but no Mastercam call is ever made.
//
// Everything Mastercam itself does (opening parts, reading tools, writing the
// library) can only be checked by running the add-in inside Mastercam.
using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace MastercamHarvest
{
    public static class HarvesterTest
    {
        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern IntPtr FindWindow(string cls, string title);
        [DllImport("user32.dll")]
        private static extern bool PostMessage(IntPtr hwnd, uint msg, IntPtr wParam, IntPtr lParam);

        private const uint WmClose = 0x0010;
        private static int _passed;
        private static int _failed;

        private static void Check(string what, bool ok)
        {
            if (ok) _passed++; else _failed++;
            Console.WriteLine((ok ? "ok    " : "FAIL  ") + what);
        }

        /// <summary>Calls one of the harvester's private helpers.</summary>
        private static object Call(string method, params object[] args)
        {
            MethodInfo m = typeof(Harvest).GetMethod(method, BindingFlags.NonPublic | BindingFlags.Static);
            if (m == null) throw new Exception("no method " + method);
            return m.Invoke(null, args);
        }

        /// <summary>The level this build writes in the index ("ok@5"): read from the source, so the test follows it.</summary>
        private static int Level()
        {
            FieldInfo f = typeof(Harvest).GetField("ReadLevel", BindingFlags.NonPublic | BindingFlags.Static);
            return (int)f.GetRawConstantValue();
        }

        // ------------------------------------------------------------------ JSON

        private static void TestJson(string dir)
        {
            Rec inner = new Rec();
            inner.Set("height", 1.5);
            inner.Set("count", 3);
            Rec r = new Rec();
            r.Set("text", "quote \" backslash \\ newline \n tab \t done");
            r.Set("path", "C:\\Jobs\\Part \u00e9.mcam");
            r.Set("control", "a\u0001b");
            r.Set("yes", true);
            r.Set("nothing", null);
            r.Set("whole", 42);
            r.Set("big", 123456789012L);
            r.Set("tenth", 0.1);
            r.Set("not_a_number", double.NaN);
            r.Set("when", new DateTime(2026, 11, 27, 9, 5, 7));
            r.Set("id", new Guid("00000000-0000-0000-0000-000000000001"));
            r.Set("kind", DayOfWeek.Friday);
            r.Set("list", new List<object> { 1, "two", inner, null });
            r.Set("empty_list", new List<object>());
            r.Set("empty", new Rec());
            r.Read("read_ok", delegate { return 7; });
            r.Read("read_fails", delegate { throw new InvalidOperationException("no"); });
            string line = Json.Line(r);
            // Kept so run_tests.cmd can have Python, a second JSON reader, parse it.
            File.WriteAllText(Path.Combine(dir, "sample.jsonl"), line + "\n" + line + "\n", new UTF8Encoding(false));

            Check("json stays on one line", line.IndexOf('\n') < 0 && line.IndexOf('\r') < 0);
            Check("json escapes quotes, backslashes and control characters",
                line.Contains("\"text\":\"quote \\\" backslash \\\\ newline \\n tab \\t done\"") && line.Contains("\"control\":\"a\\u0001b\""));
            Check("json writes true, null, whole and decimal numbers plainly",
                line.Contains("\"yes\":true") && line.Contains("\"nothing\":null") && line.Contains("\"whole\":42") &&
                line.Contains("\"big\":123456789012") && line.Contains("\"tenth\":0.1"));
            Check("a number that is not a number becomes null", line.Contains("\"not_a_number\":null"));
            Check("dates, ids and named values become text",
                line.Contains("\"when\":\"2026-11-27T09:05:07\"") && line.Contains("\"id\":\"00000000-0000-0000-0000-000000000001\"") &&
                line.Contains("\"kind\":\"Friday\""));
            Check("lists and records nest", line.Contains("\"list\":[1,\"two\",{\"height\":1.5,\"count\":3},null]") &&
                line.Contains("\"empty_list\":[]") && line.Contains("\"empty\":{}"));
            Check("a value that cannot be read is null, and reading goes on", line.Contains("\"read_ok\":7") && line.Contains("\"read_fails\":null"));
        }

        // ------------------------------------------------------------------ which files are done

        private static void TestIndex(string dir)
        {
            int level = Level();
            string index = Path.Combine(dir, "index.txt");
            string a = Path.Combine(dir, "A part.mcam");
            string b = Path.Combine(dir, "b.MCAM");
            File.WriteAllText(a, "one");
            File.WriteAllText(b, "two");
            Call("AppendIndex", index, "ok", a);
            Call("AppendIndex", index, "not_opened", b);
            Dictionary<string, string> done = (Dictionary<string, string>)Call("ReadIndex", index);
            string status;
            Check("a read file is recorded with this build's level", done.TryGetValue((string)Call("IndexKey", a), out status) && status == "ok@" + level);
            Check("a file that would not open is recorded", done.TryGetValue((string)Call("IndexKey", b), out status) && status == "not_opened@" + level);
            Check("the case of the path does not matter", done.ContainsKey((string)Call("IndexKey", a.ToUpperInvariant())));
            File.WriteAllText(a, "one, edited");
            Check("an edited file is no longer done", !done.ContainsKey((string)Call("IndexKey", a)));
            Call("AppendIndex", index, "ok", b);
            done = (Dictionary<string, string>)Call("ReadIndex", index);
            Check("the latest line for a file wins", done[(string)Call("IndexKey", b)] == "ok@" + level);

            Check("read by this build: skipped", (bool)Call("IsDone", "ok@" + level));
            Check("read by a later build: skipped", (bool)Call("IsDone", "ok@" + (level + 1)));
            Check("read by build 1 (no level written): read again", !(bool)Call("IsDone", "ok"));
            Check("read by an older build: read again", !(bool)Call("IsDone", "ok@" + (level - 1)));
            Check("would not open: tried again", !(bool)Call("IsDone", "not_opened@" + level));
            Check("crashed Mastercam, any build: skipped", (bool)Call("IsDone", "crashed") && (bool)Call("IsDone", "crashed@2"));
            Check("from a newer Mastercam, this build: skipped", (bool)Call("IsDone", "newer_version@" + level));
            Check("a read that failed in this build: skipped", (bool)Call("IsDone", "read_failed@" + level));

            // Finding part files: only Mastercam parts, subfolders only when asked.
            string sub = Path.Combine(dir, "sub");
            Directory.CreateDirectory(sub);
            File.WriteAllText(Path.Combine(sub, "c.mcam"), "x");
            File.WriteAllText(Path.Combine(sub, "old.mcx-9"), "x");
            File.WriteAllText(Path.Combine(dir, "notes.txt"), "x");
            File.WriteAllText(Path.Combine(dir, "lib.tooldb"), "x");
            Check("top folder only finds 2", ((List<string>)Call("FindPartFiles", dir, false)).Count == 2);
            Check("with subfolders finds 4", ((List<string>)Call("FindPartFiles", dir, true)).Count == 4);

            // Lengths for the duplicate rule: inch and millimetre entries of one size agree.
            Check("0.5 in and 12.7 mm agree", Call("Mm", 0.5, false).Equals(Call("Mm", 12.7, true)));
            Check("3/16 in is 4.763 mm", Call("Mm", 0.1875, false).Equals(4.763));
            Check("same text same hash, different text different hash",
                Call("ShortHash", "abc").Equals(Call("ShortHash", "abc")) && !Call("ShortHash", "abc").Equals(Call("ShortHash", "abd")));
        }

        // ------------------------------------------------------------------ the library plan

        private static ToolUse Use(string path, int slot, string cutter, string setup, string name, int operations, int number)
        {
            ToolUse u = new ToolUse();
            u.Path = path;
            u.Available = true;
            u.FileTicks = 100;
            u.Slot = slot;
            u.CutterKey = cutter;
            u.SetupKey = setup;
            u.Name = LibraryPlan.NormalName(name);
            u.Operations = operations;
            u.Numbers[number] = operations;
            return u;
        }

        private static List<LibraryEntry> Plan(params ToolUse[] uses)
        {
            int unreachable;
            return LibraryPlan.Build(new List<ToolUse>(uses), out unreachable);
        }

        private static void TestLibraryPlan()
        {
            const string A = @"C:\Parts\a.mcam", B = @"C:\Parts\b.mcam", C = @"C:\Parts\c.mcam";

            // Same dimensions, two holders: one entry, in the holder used most.
            List<LibraryEntry> plan = Plan(
                Use(A, 1, "em6", "chuck|20", "6MM EM", 2, 3),
                Use(B, 4, "em6", "collet|15", "6MM EM", 5, 3),
                Use(C, 2, "em6", "collet|15", "6MM EM", 1, 3));
            Check("one cutter in two holders is one entry", plan.Count == 1);
            Check("  in the holder and stickout most operations used", plan[0].SetupKey == "collet|15" && plan[0].Operations == 6);
            Check("  which can be copied from either file that has it", plan[0].Sources.Count == 2);

            plan = Plan(Use(A, 1, "em6", "h|1", "6MM EM", 1, 1), Use(B, 1, "em6", "h|1", "1/4 ROUGHER", 1, 1));
            Check("the same dimensions under two names is one entry", plan.Count == 1 && plan[0].Cutters == 1);

            plan = Plan(Use(A, 1, "em3-short", "h|1", "3MM EM", 2, 1), Use(B, 1, "em3-long", "h|1", "3mm  em", 7, 1));
            Check("the same name with different sizes is one entry", plan.Count == 1 && plan[0].Cutters == 2);
            Check("  and it is the size used most", plan[0].CutterKey == "em3-long");
            Check("  names are compared without regard to case or spacing", LibraryPlan.NormalName("  3MM   Em ") == "3mm em");

            // A name links two cutters, and one of them shares its size with a third name.
            plan = Plan(
                Use(A, 1, "x", "h|1", "ONE", 1, 1), Use(A, 2, "y", "h|1", "ONE", 1, 2),
                Use(B, 1, "y", "h|1", "TWO", 9, 2), Use(B, 2, "z", "h|1", "THREE", 1, 5));
            Check("links by name and by size chain into one group", plan.Count == 2);

            plan = Plan(Use(A, 1, "em6", "h|1", "6MM EM", 1, 1), Use(A, 2, "dr5", "h|1", "5MM DRILL", 1, 2));
            Check("different tools stay separate", plan.Count == 2);
            Check("tools with no name are not joined by that", Plan(Use(A, 1, "p", "h|1", "", 1, 1), Use(A, 2, "q", "h|1", "", 1, 2)).Count == 2);

            // Tool number: the one most operations used, across the whole group.
            ToolUse mixed = Use(A, 1, "em6", "h|1", "6MM EM", 5, 7);
            mixed.Numbers.Clear();
            mixed.Numbers[7] = 2;
            mixed.Numbers[12] = 3;
            plan = Plan(mixed, Use(B, 1, "em6", "h|2", "6MM EM", 1, 7), Use(C, 1, "em6", "h|2", "6MM EM", 1, 7));
            Check("the number most operations used wins", plan[0].HasNumber && plan[0].Number == 7);
            plan = Plan(Use(A, 1, "em6", "h|1", "6MM EM", 2, 9), Use(B, 1, "em6", "h|1", "6MM EM", 2, 4));
            Check("between equally used numbers the lower one is taken", plan[0].Number == 4);

            // Ties between setups: more files, then the more recently saved file.
            ToolUse later = Use(B, 1, "em6", "h|2", "6MM EM", 3, 1);
            later.FileTicks = 200;
            plan = Plan(Use(A, 1, "em6", "h|1", "6MM EM", 3, 1), later);
            Check("between equally used setups the more recently saved file's wins", plan[0].SetupKey == "h|2");

            Check("a tool no operation used is left out", Plan(Use(A, 1, "em6", "h|1", "6MM EM", 0, 1)).Count == 0);

            // A file that has changed or gone cannot be copied from.
            ToolUse gone = Use(A, 1, "em6", "h|1", "6MM EM", 9, 1);
            gone.Available = false;
            plan = Plan(gone, Use(B, 1, "em6", "h|2", "6MM EM", 1, 1));
            Check("a setup whose files are gone gives way to one that can be copied", plan.Count == 1 && plan[0].SetupKey == "h|2");
            int unreachable;
            List<LibraryEntry> none = LibraryPlan.Build(new List<ToolUse> { gone }, out unreachable);
            Check("a cutter that cannot be copied from anywhere is counted, not planned", none.Count == 0 && unreachable == 1);

            // The plan's name: the same whatever order the files were read in.
            ToolUse[] forward = { Use(A, 1, "em6", "h|1", "6MM EM", 2, 3), Use(B, 1, "dr5", "h|1", "5MM DRILL", 1, 4) };
            ToolUse[] backward = { forward[1], forward[0] };
            string signature = LibraryPlan.Signature(Plan(forward));
            Check("the plan has the same name whatever order files were read in", signature == LibraryPlan.Signature(Plan(backward)));
            Check("  and a different one when a tool number changes",
                signature != LibraryPlan.Signature(Plan(Use(A, 1, "em6", "h|1", "6MM EM", 2, 8), forward[1])));
            Check("  and a different one when a tool is added",
                signature != LibraryPlan.Signature(Plan(forward[0], forward[1], Use(C, 1, "sp", "h|1", "SPOT", 1, 6))));

            // As few files as possible are reopened.
            plan = Plan(
                Use(A, 1, "t1", "h|1", "T1", 1, 1), Use(B, 1, "t1", "h|1", "T1", 1, 1),
                Use(B, 2, "t2", "h|1", "T2", 1, 2), Use(C, 1, "t2", "h|1", "T2", 1, 2),
                Use(B, 3, "t3", "h|1", "T3", 1, 3));
            List<LibraryWork> works = LibraryPlan.ChooseFiles(plan, new HashSet<string>());
            Check("one file that holds every tool is the only one reopened", works.Count == 1 && works[0].Path == B && works[0].Copies.Count == 3);
            Check("  with the slot each tool is in", works[0].Copies[0].Value + works[0].Copies[1].Value + works[0].Copies[2].Value == 6);
            HashSet<string> avoid = new HashSet<string> { B.ToLowerInvariant() };
            works = LibraryPlan.ChooseFiles(plan, avoid);
            Check("a file to avoid is not used; the others cover what they can", works.Count == 2);
            plan[0].Written = plan[1].Written = plan[2].Written = true;
            Check("nothing is reopened for tools already written", LibraryPlan.ChooseFiles(plan, new HashSet<string>()).Count == 0);

            // The usage file: a later read of a file replaces the earlier one.
            StringBuilder text = new StringBuilder();
            text.Append(LibraryPlan.UsageBlock(A, 10, 100, new List<ToolUse> { Use(A, 1, "em6", "h|1", "6MM EM", 2, 3), Use(A, 2, "dr5", "h|1", "5MM DRILL", 1, 4) }));
            text.Append(LibraryPlan.UsageBlock(B, 20, 200, new List<ToolUse> { Use(B, 5, "em6", "h|1", "6MM EM", 4, 3) }));
            text.Append(LibraryPlan.UsageBlock(A.ToUpperInvariant(), 11, 150, new List<ToolUse> { mixed }));
            Func<string, long[]> onDisk = delegate(string path)
            {
                if (string.Equals(path, A, StringComparison.OrdinalIgnoreCase)) return new long[] { 11, 150 };
                if (path == B) return new long[] { 20, 999 };   // saved again since it was read
                return null;
            };
            List<ToolUse> parsed = LibraryPlan.ParseUsage(text.ToString().Split('\n'), onDisk);
            Check("a file read again replaces what it recorded before", parsed.Count == 2);
            ToolUse fromA = parsed.Find(delegate(ToolUse u) { return u.Slot == 1; });
            ToolUse fromB = parsed.Find(delegate(ToolUse u) { return u.Slot == 5; });
            Check("the usage file keeps slot, keys, name, operations and numbers",
                fromA != null && fromA.CutterKey == "em6" && fromA.SetupKey == "h|1" && fromA.Name == "6mm em" &&
                fromA.Operations == 5 && fromA.Numbers[7] == 2 && fromA.Numbers[12] == 3 && fromA.FileTicks == 150);
            Check("a file still as it was read can be copied from", fromA != null && fromA.Available);
            Check("a file saved again since cannot, until it is read again", fromB != null && !fromB.Available);
        }

        // ------------------------------------------------------------------ narrowing down a failure

        private static string Halve(int count, int maxTries, params int[] bad)
        {
            List<int> items = new List<int>();
            for (int i = 0; i < count; i++) items.Add(i);
            HashSet<int> culprits = new HashSet<int>(bad);
            int tries = 1, notTried = 0, asked = 0;
            List<int> found = Halving.Narrow(items, delegate(List<int> part)
            {
                asked++;
                foreach (int item in part) { if (culprits.Contains(item)) return false; }
                return true;
            }, maxTries, ref tries, ref notTried);
            found.Sort();
            List<string> text = new List<string>();
            foreach (int item in found) text.Add(item.ToString());
            return string.Join(",", text.ToArray()) + " tries=" + tries + " asked=" + asked + " notTried=" + notTried;
        }

        private static void TestHalving()
        {
            string one = Halve(67, 24, 40);
            Check("one bad item among 67 is found: " + one, one.StartsWith("40 tries=") && one.EndsWith("notTried=0"));
            Check("  in no more tries than halving needs", int.Parse(one.Split('=')[1].Split(' ')[0]) <= 15);
            string pair = Halve(67, 24, 12, 13);
            Check("two bad items side by side are both found: " + pair, pair.StartsWith("12,13 tries=") && pair.EndsWith("notTried=0"));
            string spread = Halve(67, 60, 3, 33, 66);
            Check("three bad items far apart are all found, given the tries: " + spread, spread.StartsWith("3,33,66 tries=") && spread.EndsWith("notTried=0"));
            string capped = Halve(67, 6, 3, 33, 66);
            Check("it stops at the limit and counts what it did not try: " + capped,
                capped.Contains(" tries=6 ") && capped.Contains(" asked=5 ") && !capped.EndsWith("notTried=0"));
            string none = Halve(10, 24);
            Check("when every half works nothing is blamed: " + none, none == " tries=3 asked=2 notTried=0");
            string two = Halve(2, 24, 1);
            Check("two items, one bad: " + two, two == "1 tries=3 asked=2 notTried=0");
        }

        // ------------------------------------------------------------------ pop-ups

        /// <summary>Shows a real message box on its own thread and says whether it was closed within the time.</summary>
        private static bool Show(string text, string title, MessageBoxButtons buttons, int waitMs, out DialogResult result, out Thread thread)
        {
            DialogResult got = DialogResult.None;
            Thread t = new Thread(delegate() { got = MessageBox.Show(text, title, buttons); });
            t.SetApartmentState(ApartmentState.STA);
            t.IsBackground = true;
            t.Start();
            bool closed = t.Join(waitMs);
            result = got;
            thread = t;
            return closed;
        }

        private static string Field(List<object> seen, string key)
        {
            if (seen.Count != 1) return "(" + seen.Count + " records)";
            foreach (KeyValuePair<string, object> kv in ((Rec)seen[0]).Items)
            {
                if (kv.Key == key) return kv.Value == null ? "(none)" : (string)kv.Value;
            }
            return "(no field)";
        }

        private static void Close(string title, Thread box)
        {
            PostMessage(FindWindow(null, title), WmClose, IntPtr.Zero, IntPtr.Zero);
            box.Join(3000);
        }

        /// <summary>False when a message box was left open and the run must stop.</summary>
        private static bool TestPopups()
        {
            // Mastercam's own wording, from its resource files.
            const string level = "The active level (level 5) is not visible!\nAny new entities will not be displayed\nuntil this level is made visible.";
            const string ghosted = "You have selected 3 ghosted operations...\nInclude these operations in setup sheet?";
            const string own = "ToolGuru Mastercam harvester";
            string[] okOnly = new string[] { "OK" };
            string[] yesNo = new string[] { "Yes", "No", "Cancel" };
            Check("level notice is answered OK", PopupWatcher.AnswerFor("Mastercam", level, okOnly) == "OK");
            Check("ghosted question is answered Yes", PopupWatcher.AnswerFor("Setup Sheet", ghosted, yesNo) == "Yes");
            Check("a save question is never answered", PopupWatcher.AnswerFor("Mastercam", "Save changes to PART.mcam?", yesNo) == null);
            Check("an unrelated 'not visible' message is never answered", PopupWatcher.AnswerFor("Mastercam", "The toolbar is not visible", okOnly) == null);
            Check("the Errors or Warnings box is answered OK even when its wording cannot be read", PopupWatcher.AnswerFor("Errors or Warnings", "", okOnly) == "OK");
            Check("  but not if it ever offers a choice", PopupWatcher.AnswerFor("Errors or Warnings", "", yesNo) == null);
            Check("  and not a box that only mentions those words", PopupWatcher.AnswerFor("Mastercam", "Errors or Warnings were found. Save anyway?", okOnly) == null);

            // Reading lists, which is where such a box may keep its wording.
            using (ListBox lb = new ListBox())
            {
                lb.Items.Add("The active level (level 5) is not visible!");
                lb.Items.Add("Second line");
                List<string> got = PopupWatcher.ListBoxItems(lb.Handle);
                Check("a list box's lines are read", got.Count == 2 && got[0] == "The active level (level 5) is not visible!" && got[1] == "Second line");
            }
            using (ListView lv = new ListView())
            {
                lv.View = View.Details;
                lv.Columns.Add("Type");
                lv.Columns.Add("Message");
                lv.Items.Add(new ListViewItem(new string[] { "Warning", "The active level (level 5) is not visible!" }));
                lv.Items.Add(new ListViewItem(new string[] { "Error", "Something else" }));
                List<string> got = PopupWatcher.ListViewItems(lv.Handle);
                Check("a list view's rows are read, columns joined", got.Count == 2 && got[0] == "Warning The active level (level 5) is not visible!" && got[1] == "Error Something else");
            }

            DialogResult result;
            Thread box;
            PopupWatcher.Start(own);

            bool closed = Show(level, "Mastercam", MessageBoxButtons.OK, 8000, out result, out box);
            Check("a real level notice is closed by the watcher", closed && result == DialogResult.OK);
            if (!closed) return false;
            Check("  and recorded as answered OK", Field(PopupWatcher.Drain(), "answered") == "OK");

            closed = Show(ghosted, "Mastercam", MessageBoxButtons.YesNo, 8000, out result, out box);
            Check("a real ghosted question is answered Yes", closed && result == DialogResult.Yes);
            if (!closed) return false;
            Check("  and recorded as answered Yes", Field(PopupWatcher.Drain(), "answered") == "Yes");

            closed = Show("There were one or more errors or warnings when opening the file.\n" + level, "Errors or Warnings", MessageBoxButtons.OK, 8000, out result, out box);
            Check("a real Errors or Warnings box is closed by the watcher", closed && result == DialogResult.OK);
            if (!closed) return false;
            List<object> errors = PopupWatcher.Drain();
            Check("  and recorded as answered OK, with its wording kept",
                Field(errors, "answered") == "OK" && Field(errors, "text").Contains("active level (level 5) is not visible"));

            closed = Show("Save changes to PART.mcam?", "Mastercam test - unknown", MessageBoxButtons.OK, 2000, out result, out box);
            Check("an unknown pop-up is left open", !closed);
            Check("  but still recorded, as not answered", Field(PopupWatcher.Drain(), "answered") == "(none)");
            List<string> seenByAutomation = PopupWatcher.ByAutomation(FindWindow(null, "Mastercam test - unknown"));
            Check("the accessibility route reads a box's wording", seenByAutomation.Contains("Save changes to PART.mcam?"));
            Check("  and leaves out the button", !seenByAutomation.Contains("OK"));
            Close("Mastercam test - unknown", box);

            closed = Show(level, own, MessageBoxButtons.OK, 2000, out result, out box);
            Check("the harvester's own boxes are never touched", !closed && PopupWatcher.Drain().Count == 0);
            Close(own, box);

            PopupWatcher.Stop();
            closed = Show(level, "Mastercam test - stopped", MessageBoxButtons.OK, 1500, out result, out box);
            Check("nothing is answered once the watcher is stopped", !closed);
            Close("Mastercam test - stopped", box);
            return true;
        }

        public static int Main(string[] argv)
        {
            string dir = argv.Length > 0 ? argv[0] : Path.Combine(Path.GetTempPath(), "toolguru_harvester_test");
            if (Directory.Exists(dir)) Directory.Delete(dir, true);
            Directory.CreateDirectory(dir);

            TestJson(dir);
            TestIndex(dir);
            TestLibraryPlan();
            TestHalving();
            if (!TestPopups())
            {
                Console.WriteLine("STOPPED: a message box is still open");
                return 1;
            }

            Console.WriteLine(_failed == 0 ? "ALL PASSED (" + _passed + " checks)" : _failed + " FAILED of " + (_passed + _failed));
            return _failed == 0 ? 0 : 1;
        }
    }
}
