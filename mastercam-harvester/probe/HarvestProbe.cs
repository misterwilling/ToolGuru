// MastercamHarvest feasibility probe - Mastercam 2022 NET-Hook.
//
// READ-ONLY BY DESIGN. This file must never call any of:
//   FileManager.Save / SaveAs / SaveSome / SaveMCamDataToFile,
//   Entity.Commit / Delete, Operation.Regenerate / MarkDirty / Post.
// It opens each part file found in the "TestParts" folder next to this DLL,
// reads what the API exposes, and closes it again without saving.
// The only files it writes are its own report and log next to the DLL, and
// test .tooldb files in the "tooldb_tests" folder next to the DLL.
//
// Written in C# 5 syntax so the in-box .NET Framework compiler can build it.

using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Runtime.ExceptionServices;
using System.Security.Cryptography;
using System.Text;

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

        /// <summary>Reads one value; a failure is recorded in place of the value, never dropped.</summary>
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
                Set(key, Probe.Unreadable(ex));
                Probe.NoteFailure(key, ex);
                return false;
            }
        }
    }

    internal static class Json
    {
        public static string Write(object value)
        {
            StringBuilder sb = new StringBuilder();
            WriteValue(sb, value, 0);
            sb.AppendLine();
            return sb.ToString();
        }

        private static void WriteValue(StringBuilder sb, object v, int depth)
        {
            if (v == null) { sb.Append("null"); return; }
            if (v is string) { WriteString(sb, (string)v); return; }
            if (v is bool) { sb.Append((bool)v ? "true" : "false"); return; }
            if (v is double || v is float)
            {
                double d = Convert.ToDouble(v, CultureInfo.InvariantCulture);
                if (double.IsNaN(d) || double.IsInfinity(d)) { WriteString(sb, d.ToString(CultureInfo.InvariantCulture)); return; }
                sb.Append(d.ToString("R", CultureInfo.InvariantCulture));
                return;
            }
            if (v is sbyte || v is byte || v is short || v is ushort || v is int || v is uint || v is long || v is ulong || v is decimal)
            {
                sb.Append(Convert.ToString(v, CultureInfo.InvariantCulture));
                return;
            }
            if (v is DateTime) { WriteString(sb, ((DateTime)v).ToString("yyyy-MM-ddTHH:mm:ss", CultureInfo.InvariantCulture)); return; }
            if (v is Enum)
            {
                WriteString(sb, v.ToString() + " (" + Convert.ToInt64(v, CultureInfo.InvariantCulture).ToString(CultureInfo.InvariantCulture) + ")");
                return;
            }
            Rec rec = v as Rec;
            if (rec != null)
            {
                if (rec.Items.Count == 0) { sb.Append("{}"); return; }
                sb.Append('{');
                for (int i = 0; i < rec.Items.Count; i++)
                {
                    sb.AppendLine(i == 0 ? "" : ",");
                    Indent(sb, depth + 1);
                    WriteString(sb, rec.Items[i].Key);
                    sb.Append(": ");
                    WriteValue(sb, rec.Items[i].Value, depth + 1);
                }
                sb.AppendLine();
                Indent(sb, depth);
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
                    sb.AppendLine(any ? "," : "");
                    any = true;
                    Indent(sb, depth + 1);
                    WriteValue(sb, item, depth + 1);
                }
                if (any) { sb.AppendLine(); Indent(sb, depth); }
                sb.Append(']');
                return;
            }
            WriteString(sb, v.ToString());
        }

        private static void Indent(StringBuilder sb, int depth)
        {
            sb.Append(' ', depth * 2);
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
                        if (c < ' ') sb.Append("\\u" + ((int)c).ToString("x4", CultureInfo.InvariantCulture));
                        else sb.Append(c);
                        break;
                }
            }
            sb.Append('"');
        }
    }

    internal static class Probe
    {
        public const string Version = "4";
        public const string ReportName = "probe_report_v4.json";
        public const string LogName = "probe_log_v4.txt";
        public const string PostingDirName = "posting_test";
        public const string TooldbDirName = "tooldb_tests";
        public const string SetupSheetDirName = "setup_sheet_xml";

        // Version 2 answered the tool-library questions; its tests stay here as working
        // examples but are switched off so they do not rewrite the test libraries.
        private const bool RunTooldbTests = false;

        private static StreamWriter _log;
        private static readonly Dictionary<string, int> _failures = new Dictionary<string, int>();
        private static readonly Dictionary<string, string> _failureSample = new Dictionary<string, string>();

        public static string Unreadable(Exception ex)
        {
            return "NOT READABLE: " + ex.GetType().Name + ": " + ex.Message;
        }

        public static void NoteFailure(string key, Exception ex)
        {
            int n;
            _failures.TryGetValue(key, out n);
            _failures[key] = n + 1;
            if (!_failureSample.ContainsKey(key)) _failureSample[key] = ex.GetType().Name + ": " + ex.Message;
            Log("  could not read '" + key + "': " + ex.GetType().Name + ": " + ex.Message);
        }

        public static void Log(string line)
        {
            if (_log == null) return;
            _log.WriteLine(DateTime.Now.ToString("HH:mm:ss.fff", CultureInfo.InvariantCulture) + "  " + line);
        }

        // ------------------------------------------------------------------ entry

        [HandleProcessCorruptedStateExceptions]
        public static void Run()
        {
            string baseDir = FindBaseDir();
            if (baseDir == null)
            {
                McDialogs.Error("Could not work out which folder this add-in was loaded from, so there is nowhere to look for TestParts. Nothing was opened.", "MastercamHarvest probe");
                return;
            }

            string partsDir = Path.Combine(baseDir, "TestParts");
            List<string> parts = FindPartFiles(partsDir);
            if (parts.Count == 0)
            {
                McDialogs.OK("No Mastercam part files were found in:\n\n" + partsDir + "\n\nCopy two or three part files into that folder and run the add-in again. Nothing was opened.", "MastercamHarvest probe");
                return;
            }

            Mastercam.IO.Types.DialogReturnType answer = McDialogs.YesNo(
                "This probe will open " + parts.Count + " part file(s) from:\n\n" + partsDir +
                "\n\nIt only reads. It never saves a part file." +
                "\n\nWhatever is open in Mastercam right now will be CLOSED WITHOUT SAVING." +
                "\n\nContinue?",
                "MastercamHarvest probe");
            if (answer != Mastercam.IO.Types.DialogReturnType.Yes) return;

            Mastercam.IO.Types.DialogReturnType postAnswer = McDialogs.YesNo(
                "Optional extra test: post ONE transform operation, to see exactly which tools it runs." +
                "\n\nThis writes an NC file into the probe's own folder. It briefly replaces, then puts back, the scratch NCI file Mastercam keeps for that program." +
                "\n\nYour post processor may show its own prompts, and it may take a minute or two." +
                "\n\nRun this extra test?",
                "MastercamHarvest probe");
            _allowPosting = postAnswer == Mastercam.IO.Types.DialogReturnType.Yes;
            _postingDone = false;

            _failures.Clear();
            _failureSample.Clear();
            _log = new StreamWriter(Path.Combine(baseDir, LogName), false, new UTF8Encoding(false));
            _log.AutoFlush = true;
            if (RunTooldbTests) PrepareTooldbDir(baseDir);
            _setupSheetsWritten = 0;

            Rec report = new Rec();
            Stopwatch total = Stopwatch.StartNew();
            try
            {
                Log("probe version " + Version + " started; " + parts.Count + " file(s)");
                report.Set("probe_version", Version);
                report.Set("posting_test_allowed_by_user", _allowPosting);
                report.Set("run_started", DateTime.Now);
                report.Set("environment", DescribeEnvironment());
                report.Set("parts_folder", partsDir);
                report.Set("part_file_count", parts.Count);

                List<object> files = new List<object>();
                Rec tooldbTest = null;
                foreach (string path in parts)
                {
                    Rec fileRec = new Rec();
                    files.Add(fileRec);
                    bool opened = ProbeFile(path, fileRec);
                    if (opened)
                    {
                        fileRec.Set("operations_by_tool", OperationsByTool());
                        WriteReport(baseDir, report, files, tooldbTest, total, false);
                        fileRec.Set("selection_for_setup_sheet", SelectCleanOperations());
                        fileRec.Set("setup_sheet", SetupSheetTest(baseDir, path));
                        WriteReport(baseDir, report, files, tooldbTest, total, false);
                        if (_allowPosting && !_postingDone)
                        {
                            Rec posting = PostingTest(baseDir, path);
                            if (posting != null) { fileRec.Set("posting_test", posting); _postingDone = true; }
                        }
                        if (RunTooldbTests)
                        {
                            if (tooldbTest == null)
                            {
                                Rec attempt = TooldbMatrix();
                                if (attempt != null) tooldbTest = attempt;
                            }
                            fileRec.Set("combined_library_add", CombinedAdd());
                            CollectClones(Path.GetFileName(path));
                        }
                    }
                    WriteReport(baseDir, report, files, tooldbTest, total, false);
                }

                if (RunTooldbTests)
                {
                    report.Set("combined_library_result", CombinedReadBack());
                    WriteReport(baseDir, report, files, tooldbTest, total, false);
                    // Last, because it leans on copies of tools from parts that are no longer open.
                    report.Set("cross_part_similarity", CrossPartSimilarity());
                    WriteReport(baseDir, report, files, tooldbTest, total, false);
                }

                Rec closing = new Rec();
                Log("closing the last part without saving (FileManager.New)");
                closing.Read("file_new_returned", delegate { return McFileManager.New(); });
                closing.Read("current_file_name_after_new", delegate { return McFileManager.CurrentFileName; });
                report.Set("close_last_part", closing);

                // Hash every part again now that Mastercam has let go of all of them.
                foreach (object o in files) RecheckFileOnDisk((Rec)o);

                WriteReport(baseDir, report, files, tooldbTest, total, true);
                Log("finished in " + total.Elapsed.TotalSeconds.ToString("F1", CultureInfo.InvariantCulture) + " s");
            }
            catch (Exception ex)
            {
                Log("FATAL: " + ex);
                report.Set("fatal_error", ex.ToString());
                try { File.WriteAllText(Path.Combine(baseDir, ReportName), Json.Write(report), new UTF8Encoding(false)); }
                catch (Exception) { }
                McDialogs.Error("The probe stopped early:\n\n" + ex.Message + "\n\nNo part file was saved. Details are in " + LogName + ".", "MastercamHarvest probe");
                return;
            }
            finally
            {
                if (_log != null) { _log.Dispose(); _log = null; }
            }

            StringBuilder done = new StringBuilder();
            done.Append("Probe finished. No part file was saved.\n\n");
            if (!RunTooldbTests)
            {
                done.Append("Setup sheet data was written for " + _setupSheetsWritten + " of " + parts.Count + " part file(s).\n\nNothing to check in Mastercam this time.");
            }
            else if (_librariesWithTools.Count == 0)
            {
                done.Append("None of the test tool libraries ended up with a tool in it, so there is nothing to check in the Tool Manager.");
            }
            else
            {
                done.Append("Test tool libraries that have tools in them (in the tooldb_tests folder):\n");
                int shown = 0;
                foreach (string lib in _librariesWithTools)
                {
                    if (shown++ >= 12) { done.Append("  ...and " + (_librariesWithTools.Count - 12) + " more\n"); break; }
                    done.Append("  " + lib + "\n");
                }
                done.Append("\nPlease open the LAST one listed in the Tool Manager and check the tools and holders look right.");
            }
            McDialogs.OK(done.ToString(), "MastercamHarvest probe");
        }

        private static void WriteReport(string baseDir, Rec report, List<object> files, Rec tooldbTest, Stopwatch total, bool complete)
        {
            Rec outRec = new Rec();
            foreach (KeyValuePair<string, object> kv in report.Items) outRec.Set(kv.Key, kv.Value);
            outRec.Set("run_complete", complete);
            outRec.Set("total_seconds", Math.Round(total.Elapsed.TotalSeconds, 2));
            if (tooldbTest != null) outRec.Set("tooldb_test", tooldbTest);
            else outRec.Set("tooldb_test", RunTooldbTests ? "NOT RUN: no opened part had a tool assembly to copy" : "NOT RUN: switched off in this version (see version 2)");

            List<object> failureList = new List<object>();
            foreach (KeyValuePair<string, int> kv in _failures)
            {
                Rec f = new Rec();
                f.Set("field", kv.Key);
                f.Set("times_failed", kv.Value);
                f.Set("first_error", _failureSample[kv.Key]);
                failureList.Add(f);
            }
            outRec.Set("fields_that_failed_to_read", failureList);
            outRec.Set("files", files);
            File.WriteAllText(Path.Combine(baseDir, ReportName), Json.Write(outRec), new UTF8Encoding(false));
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

        private static List<string> FindPartFiles(string partsDir)
        {
            List<string> found = new List<string>();
            if (!Directory.Exists(partsDir)) return found;
            foreach (string path in Directory.GetFiles(partsDir))
            {
                string ext = Path.GetExtension(path).ToLowerInvariant();
                if (ext == ".mcam" || ext == ".emcam" || ext.StartsWith(".mcx", StringComparison.Ordinal)) found.Add(path);
            }
            found.Sort(StringComparer.OrdinalIgnoreCase);
            return found;
        }

        private static Rec DescribeEnvironment()
        {
            Rec env = new Rec();
            env.Read("host_process", delegate { return Path.GetFileName(Process.GetCurrentProcess().MainModule.FileName); });
            env.Read("host_file_version", delegate { return Process.GetCurrentProcess().MainModule.FileVersionInfo.FileVersion; });
            env.Read("nethook_assembly", delegate { return typeof(NetHook3App).Assembly.GetName().Version.ToString(); });
            env.Read("toolnetapi_assembly", delegate { return typeof(TlMgr).Assembly.GetName().Version.ToString(); });
            env.Read("clr", delegate { return Environment.Version.ToString(); });
            env.Read("probe_loaded_from_disk", delegate { return !string.IsNullOrEmpty(Assembly.GetExecutingAssembly().Location); });
            env.Read("part_extension", delegate { return McFileManager.PartExtension; });
            return env;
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

        private static readonly Dictionary<Rec, string> _pathOf = new Dictionary<Rec, string>();
        private static readonly Dictionary<Rec, string> _hashBefore = new Dictionary<Rec, string>();
        private static readonly Dictionary<Rec, DateTime> _writeTimeBefore = new Dictionary<Rec, DateTime>();

        [HandleProcessCorruptedStateExceptions]
        private static bool ProbeFile(string path, Rec f)
        {
            Log("---- " + Path.GetFileName(path));
            _pathOf[f] = path;
            f.Set("file_name", Path.GetFileName(path));
            f.Read("size_bytes", delegate { return new FileInfo(path).Length; });
            f.Read("disk_created", delegate { return File.GetCreationTime(path); });
            f.Read("disk_modified", delegate { return File.GetLastWriteTime(path); });
            f.Set("disk_dates_note", "disk_created is the date this COPY was made; disk_modified normally survives copying. part_history below comes from inside the file.");
            f.Read("sha256_before_open", delegate
            {
                string h = Sha256(path);
                _hashBefore[f] = h;
                _writeTimeBefore[f] = File.GetLastWriteTimeUtc(path);
                return h;
            });
            f.Read("mastercam_file_version", delegate { return McFileManager.MastercamFileVersion(path); });

            Stopwatch sw = Stopwatch.StartNew();
            bool opened = false;
            Log("opening");
            f.Read("open_returned", delegate { opened = McFileManager.Open(path); return opened; });
            sw.Stop();
            f.Set("open_seconds", Math.Round(sw.Elapsed.TotalSeconds, 2));
            f.Set("open_seconds_note", "a long time here usually means Mastercam showed a pop-up that had to be answered by hand");
            Log("open returned " + opened + " after " + sw.Elapsed.TotalSeconds.ToString("F1", CultureInfo.InvariantCulture) + " s");
            f.Read("current_file_name_after_open", delegate { return McFileManager.CurrentFileName; });
            if (!opened)
            {
                f.Set("result", "NOT OPENED - nothing else could be read from this file");
                return false;
            }

            f.Read("file_descriptor", delegate { return McFileManager.GetFileDescriptor(); });
            ReadPartHistory(f);

            Dictionary<int, McGroup> groupsById = new Dictionary<int, McGroup>();
            f.Read("groups", delegate { return ReadGroups(groupsById); });

            List<TlAssembly> assemblies = new List<TlAssembly>();
            TlMgr mgr = null;
            f.Read("tool_manager_reachable", delegate { mgr = TlServices.GetTlMgr(); return mgr != null; });
            if (mgr != null)
            {
                f.Read("tool_manager_item_count", delegate { return mgr.Size(); });
                f.Read("tool_assembly_count", delegate
                {
                    List<TlAssembly> got = mgr.GetAssemblies();
                    if (got != null) assemblies.AddRange(got);
                    return assemblies.Count;
                });
            }

            ReadOperations(f, groupsById, mgr, assemblies);

            List<object> asmRecs = new List<object>();
            foreach (TlAssembly a in assemblies) asmRecs.Add(DescribeAssembly(a));
            f.Set("tool_assemblies_in_part", asmRecs);

            f.Read("cycle_time_all_operations_seconds", delegate { return McOpsManager.CalcCycleTime(true); });
            f.Set("result", "opened and read");
            return true;
        }

        [HandleProcessCorruptedStateExceptions]
        private static void RecheckFileOnDisk(Rec f)
        {
            string path;
            if (!_pathOf.TryGetValue(f, out path)) return;
            f.Read("sha256_after_run", delegate { return Sha256(path); });
            f.Read("file_unchanged_on_disk", delegate
            {
                string before;
                DateTime timeBefore;
                if (!_hashBefore.TryGetValue(f, out before) || !_writeTimeBefore.TryGetValue(f, out timeBefore))
                    return "UNKNOWN: the file could not be hashed before opening";
                bool same = Sha256(path) == before && File.GetLastWriteTimeUtc(path) == timeBefore;
                if (!same) Log("WARNING: " + Path.GetFileName(path) + " changed on disk during the run");
                return same;
            });
        }

        private static void ReadPartHistory(Rec f)
        {
            f.Read("part_history", delegate
            {
                List<object> stamps = new List<object>();
                DateTime oldest = DateTime.MaxValue;
                DateTime newest = DateTime.MinValue;
                IEnumerable<DateTime> history = McSearch.GetPartHistory();
                if (history != null)
                {
                    foreach (DateTime d in history)
                    {
                        stamps.Add(d);
                        if (d < oldest) oldest = d;
                        if (d > newest) newest = d;
                    }
                }
                Rec h = new Rec();
                h.Set("count", stamps.Count);
                h.Set("oldest", stamps.Count > 0 ? (object)oldest : null);
                h.Set("newest", stamps.Count > 0 ? (object)newest : null);
                h.Set("all", stamps);
                return h;
            });
        }

        private static object ReadGroups(Dictionary<int, McGroup> groupsById)
        {
            List<McGroup> all = new List<McGroup>();
            int n = McGroups.GetAllGroups(all, false);
            List<object> recs = new List<object>();
            for (int i = 0; i < all.Count; i++)
            {
                McGroup g = all[i];
                if (g == null) continue;
                Rec r = new Rec();
                int id = -1;
                r.Read("id", delegate { id = g.ID; return id; });
                r.Read("name", delegate { return g.Name; });
                bool isMachine = false;
                r.Read("is_machine_group", delegate { isMachine = g.IsMachineGroup(); return isMachine; });
                r.Read("is_toolpath_group", delegate { return g.IsToolpathGroup(); });
                r.Read("parent_id", delegate { McGroup p = g.GetParentGroup(); return p == null ? (object)null : p.ID; });
                if (isMachine)
                {
                    r.Read("machine_name_GroupManager", delegate { return McGroups.GetMachineNameInGroup(g); });
                    r.Read("machine_name_MachineDefManager", delegate { return McMachineDefs.GetMachineName(g); });
                    r.Read("machine_description", delegate { return McMachineDefs.GetMachineDescription(g); });
                    r.Read("machine_group_comment", delegate { return McMachineDefs.GetMachineGroupComment(g); });
                }
                if (id >= 0) groupsById[id] = g;
                recs.Add(r);
            }
            Rec outRec = new Rec();
            outRec.Set("GetAllGroups_returned", n);
            outRec.Set("list", recs);
            return outRec;
        }

        // ------------------------------------------------------------------ operations

        [HandleProcessCorruptedStateExceptions]
        private static void ReadOperations(Rec f, Dictionary<int, McGroup> groupsById, TlMgr mgr, List<TlAssembly> assemblies)
        {
            McOperation[] ops = null;
            int[] ids = null;
            f.Read("operation_count_GetOperations", delegate { ops = McSearch.GetOperations(); return ops == null ? 0 : ops.Length; });
            f.Read("operation_count_GetOperationIDs", delegate { ids = McSearch.GetOperationIDs(false); return ids == null ? 0 : ids.Length; });
            f.Read("operation_count_GetOperationData", delegate { McOpData[] all = McSearch.GetOperationData(); return all == null ? 0 : all.Length; });

            HashSet<int> seen = new HashSet<int>();
            List<object> opRecs = new List<object>();
            if (ops != null)
            {
                for (int i = 0; i < ops.Length; i++)
                {
                    McOperation op = ops[i];
                    if (op == null) { opRecs.Add("NOT READABLE: GetOperations returned an empty slot at index " + i); continue; }
                    int id = -1;
                    try { id = op.GetOperationID(); } catch (Exception) { }
                    seen.Add(id);
                    Log("op " + (i + 1) + "/" + ops.Length + " id " + id);
                    opRecs.Add(DescribeOperation(op, id, groupsById, mgr, assemblies));
                }
            }

            // Operations the ID list knows about but GetOperations() did not hand back.
            List<object> missed = new List<object>();
            if (ids != null)
            {
                for (int i = 0; i < ids.Length; i++)
                {
                    int id = ids[i];
                    if (seen.Contains(id)) continue;
                    Log("op id " + id + " was not returned by GetOperations; trying GetOperation(id)");
                    McOperation op = null;
                    try { op = McSearch.GetOperation(id); } catch (Exception ex) { NoteFailure("SearchManager.GetOperation", ex); }
                    if (op != null)
                    {
                        Rec r = DescribeOperation(op, id, groupsById, mgr, assemblies);
                        r.Set("found_via", "GetOperation(id) only - not in GetOperations()");
                        opRecs.Add(r);
                    }
                    else
                    {
                        Rec r = new Rec();
                        r.Set("operation_id", id);
                        r.Set("operation_object", "NOT READABLE: neither GetOperations() nor GetOperation(id) returned this operation");
                        AddOpData(r, id, groupsById);
                        missed.Add(r);
                    }
                }
            }
            f.Set("operations", opRecs);
            f.Set("operations_with_no_operation_object", missed);
        }

        private static McOpData AddOpData(Rec r, int id, Dictionary<int, McGroup> groupsById)
        {
            McOpData data = null;
            Rec d = new Rec();
            bool ok = d.Read("valid", delegate { data = McSearch.GetOperationData(id); return data != null && data.IsValid; });
            if (ok && data != null)
            {
                d.Read("op_code", delegate { return data.OpCode; });
                d.Read("product_type", delegate { return data.ProductType; });
                d.Read("comment", delegate { return data.Comment; });
                d.Read("machine_group_id", delegate { return data.MachineGroupID; });
                d.Read("toolpath_group_id", delegate { return data.ToolpathGroupID; });
                d.Read("tool_number", delegate { return data.ToolNumber; });
                d.Read("tool_slot", delegate { return data.ToolSlot; });
                d.Read("tool_material_code", delegate { return data.ToolMaterial; });
                d.Read("spindle_speed", delegate { return data.SpindleSpeed; });
                d.Read("max_spindle_speed", delegate { return data.MaxSpindleSpeed; });
                d.Read("is_spindle_css", delegate { return data.IsSpindleCSS; });
                d.Read("feed_rate", delegate { return data.FeedRate; });
                d.Read("plunge_rate", delegate { return data.PlungeRate; });
                d.Read("retract_rate", delegate { return data.RetractRate; });
                d.Read("dirty", delegate { return data.Dirty; });
                d.Read("is_transform_op", delegate { return data.TransformOp; });
                d.Read("nci_name", delegate { return data.NCIName; });
                d.Read("tool_plane_name", delegate { return data.ToolPlaneName; });
                d.Read("wcs_name", delegate { return data.WCSPlaneName; });
            }
            r.Set("op_data", d);
            return ok ? data : null;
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

        [HandleProcessCorruptedStateExceptions]
        private static Rec DescribeOperation(McOperation op, int id, Dictionary<int, McGroup> groupsById, TlMgr mgr, List<TlAssembly> assemblies)
        {
            Rec r = new Rec();
            r.Set("operation_id", id);
            r.Read("name", delegate { return op.Name; });
            r.Read("net_class", delegate { return op.GetType().Name; });
            r.Read("type", delegate { return op.Type; });
            r.Read("type_number", delegate { return (int)op.Type; });
            int groupNumber = -1;
            r.Read("group_number", delegate { groupNumber = op.GroupNumber; return groupNumber; });

            McOpData data = AddOpData(r, id, groupsById);

            // Machine group: prefer the id OpData gives, else walk up from the operation's own group.
            r.Read("machine_group", delegate
            {
                Rec m = new Rec();
                McGroup mg = null;
                string how = "not found";
                if (data != null && groupsById.TryGetValue(data.MachineGroupID, out mg)) how = "OpData.MachineGroupID";
                if (mg == null)
                {
                    McGroup own;
                    if (groupsById.TryGetValue(groupNumber, out own)) { mg = MachineGroupOf(own); if (mg != null) how = "walked up from Operation.GroupNumber"; }
                }
                m.Set("found_by", how);
                if (mg != null)
                {
                    McGroup found = mg;
                    m.Read("id", delegate { return found.ID; });
                    m.Read("name", delegate { return found.Name; });
                    m.Read("machine_name", delegate { return McGroups.GetMachineNameInGroup(found); });
                }
                return m;
            });
            r.Read("toolpath_group_name", delegate
            {
                McGroup own;
                return groupsById.TryGetValue(groupNumber, out own) ? (object)own.Name : null;
            });

            bool dirty = true;
            bool dirtyKnown = r.Read("dirty", delegate { dirty = op.Dirty; return dirty; });
            r.Read("locked", delegate { return op.Locked; });
            r.Read("timestamp", delegate { return op.TimeStamp; });
            r.Read("spindle_speed", delegate { return op.SpindleSpeed; });
            r.Read("feed_rate", delegate { return op.FeedRate; });
            r.Read("plunge_rate", delegate { return op.PlungeRate; });
            r.Read("retract_rate", delegate { return op.RetractRate; });
            r.Read("length_offset", delegate { return op.LengthOffset; });
            r.Read("diameter_offset", delegate { return op.DiameterOffset; });
            r.Read("nci_name", delegate { return op.NCIName; });

            if (dirtyKnown && !dirty)
            {
                r.Read("cycle_time_seconds", delegate { return op.CalcCycleTime(); });
            }
            else
            {
                r.Set("cycle_time_seconds", dirtyKnown
                    ? "NOT READ: the toolpath is dirty (needs regenerating), and this probe never regenerates"
                    : "NOT READ: could not tell whether the toolpath is dirty");
            }

            McTool tool = null;
            bool toolOk = r.Read("has_tool", delegate { tool = op.OperationTool; return tool != null; });
            int slot = -1;
            int toolNumber = -1;
            if (toolOk && tool != null)
            {
                Rec t = DescribeTool(tool);
                r.Set("tool", t);
                try { slot = tool.Slot; } catch (Exception) { }
                try { toolNumber = tool.Number; } catch (Exception) { }
            }
            else
            {
                r.Set("tool", toolOk ? "NOT READABLE: Operation.OperationTool returned nothing for this operation" : "NOT READABLE: see has_tool");
            }

            r.Read("holder", delegate
            {
                McToolHolder.Holder h = new McToolHolder.Holder();
                bool found = McToolHolder.GetMillHolderFromOperation(id, ref h);
                Rec hr = new Rec();
                hr.Set("found", found);
                if (found && h != null)
                {
                    hr.Set("name", h.HolderName);
                    hr.Set("library_name", h.HolderLibName);
                    hr.Set("overall_height", h.OverallHeight);
                    hr.Set("max_diameter", h.MaxDiameter);
                    hr.Set("segment_count", h.HolderSegmentsCount);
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
                }
                return hr;
            });

            r.Set("tool_assembly", MatchAssembly(mgr, assemblies, slot, toolNumber, data));
            return r;
        }

        private static Rec DescribeTool(McTool tool)
        {
            Rec t = new Rec();
            t.Read("type", delegate { return tool.ToolTypeID; });
            t.Read("is_mill_tool", delegate { return tool.IsMillTool; });
            t.Read("is_drill_tool", delegate { return tool.IsDrillTool; });
            t.Read("name", delegate { return tool.Name; });
            t.Read("number", delegate { return tool.Number; });
            t.Read("slot_internal_id", delegate { return tool.Slot; });
            t.Read("is_metric", delegate { return tool.IsMetric; });
            t.Read("diameter", delegate { return tool.Diameter; });
            t.Read("corner_radius", delegate { return tool.CornerRadius; });
            t.Read("radius_type", delegate { return tool.RadiusType; });
            t.Read("flute_length", delegate { return tool.FluteLength; });
            t.Read("shoulder_length", delegate { return tool.ShoulderLength; });
            t.Read("overall_length", delegate { return tool.Length; });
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
            t.Read("material_name", delegate
            {
                int code = tool.Material;
                return Enum.IsDefined(typeof(McOpData.Materials), code) ? ((McOpData.Materials)code).ToString() : "unknown code " + code;
            });
            t.Read("length_offset", delegate { return tool.LengthOffset; });
            t.Read("diameter_offset", delegate { return tool.DiameterOffset; });
            t.Read("legacy_holder_diameter", delegate { return tool.HolderDia; });
            t.Read("legacy_holder_length", delegate { return tool.HolderLength; });
            t.Read("tool_default_rpm", delegate { return tool.RPM; });
            t.Read("tool_default_feed", delegate { return tool.Feed; });
            t.Read("tool_default_plunge", delegate { return tool.PlungeFeed; });
            t.Read("coolant", delegate { return tool.Coolant; });
            t.Read("custom_geometry_file", delegate { return tool.FileName; });
            return t;
        }

        // ------------------------------------------------------------------ tool assemblies

        [HandleProcessCorruptedStateExceptions]
        private static Rec MatchAssembly(TlMgr mgr, List<TlAssembly> assemblies, int slot, int toolNumber, McOpData data)
        {
            Rec m = new Rec();
            if (mgr == null) { m.Set("matched", "NOT READABLE: the tool manager could not be reached for this part"); return m; }
            if (slot < 0) { m.Set("matched", "NOT READABLE: the operation's tool has no slot number to look up"); return m; }

            TlAssembly hit = null;
            string how = null;

            // 1. The assembly whose slot equals the operation tool's slot.
            int slotHits = 0;
            foreach (TlAssembly a in assemblies)
            {
                int aSlot = -1;
                try { aSlot = a.Slot; } catch (Exception) { }
                if (aSlot == slot) { slotHits++; if (hit == null) { hit = a; how = "assembly slot equals operation tool slot"; } }
            }
            m.Set("assemblies_with_same_slot", slotHits);

            // 2. Ask the tool manager directly (recorded even when 1 succeeded, to compare).
            m.Read("TlMgr_Find_by_slot", delegate
            {
                TlAssembly probe = new TlAssembly();
                bool ok = mgr.Find(slot, ref probe);
                if (ok && hit == null && probe != null) { hit = probe; how = "TlMgr.Find(slot)"; }
                return ok;
            });
            m.Read("TlMgr_IDBySlot", delegate { return mgr.IDBySlot(slot).ToString(); });

            // 3. Same tool number inside the same machine group.
            if (hit == null && toolNumber >= 0)
            {
                int machineGroup = -1;
                try { if (data != null) machineGroup = data.MachineGroupID; } catch (Exception) { }
                foreach (TlAssembly a in assemblies)
                {
                    try
                    {
                        if (a.ToolNumber == toolNumber && (machineGroup < 0 || a.MachineGroup == machineGroup)) { hit = a; how = "same tool number and machine group (weaker match)"; break; }
                    }
                    catch (Exception) { }
                }
            }

            m.Set("matched", hit != null);
            m.Set("matched_by", how == null ? "no match" : how);
            if (hit != null)
            {
                TlAssembly a = hit;
                m.Read("assembly_name", delegate { return a.Name; });
                m.Read("assembly_slot", delegate { return a.Slot; });
                m.Read("tool_projection_stickout", delegate { return a.GetToolProjection(); });
                m.Read("stickout_property", delegate { return a.Stickout; });
                m.Read("gauge_length", delegate { return a.GetGaugeLength(); });
            }
            return m;
        }

        [HandleProcessCorruptedStateExceptions]
        private static Rec DescribeAssembly(TlAssembly a)
        {
            Rec r = new Rec();
            r.Read("name", delegate { return a.Name; });
            r.Read("description", delegate { return a.Description; });
            r.Read("slot", delegate { return a.Slot; });
            r.Read("id", delegate { return a.GetID().ToString(); });
            r.Read("tool_number", delegate { return a.ToolNumber; });
            r.Read("machine_group", delegate { return a.MachineGroup; });
            r.Read("is_metric", delegate { return a.IsMetric; });
            r.Read("tool_projection_stickout", delegate { return a.GetToolProjection(); });
            r.Read("stickout_property", delegate { return a.Stickout; });
            r.Read("stickout_inch", delegate { return a.GetStickout(false); });
            r.Read("stickout_mm", delegate { return a.GetStickout(true); });
            r.Read("gauge_length", delegate { return a.GetGaugeLength(); });
            r.Read("total_holder_length", delegate { return a.GetTotalHolderLength(); });
            r.Read("length_offset", delegate { return a.LengthOffsetNum; });
            r.Read("diameter_offset", delegate { return a.DiameterOffsetNum; });

            bool hasHolder = false;
            r.Read("has_main_holder", delegate { hasHolder = a.HasMainHolder(); return hasHolder; });
            if (hasHolder)
            {
                r.Read("main_holder", delegate
                {
                    TlHolder h = a.MainHolder;
                    if (h == null) return "NOT READABLE: MainHolder returned nothing";
                    Rec hr = new Rec();
                    hr.Read("name", delegate { return h.Name; });
                    hr.Read("library_name", delegate { return h.LibraryName; });
                    hr.Read("net_class", delegate { return h.GetType().Name; });
                    hr.Read("is_default_holder", delegate { return h.IsDefaultHolder(); });
                    hr.Read("is_metric", delegate { return h.IsMetric; });
                    hr.Read("height", delegate { return h.GetHeight(); });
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
            r.Read("has_main_tool", delegate { hasTool = a.HasMainTool(); return hasTool; });
            if (hasTool)
            {
                r.Read("main_tool", delegate
                {
                    TlToolMill t = a.GetMillTool();
                    if (t == null) return "NOT READABLE: GetMillTool returned nothing (not a mill tool?)";
                    Rec tr = new Rec();
                    tr.Read("name", delegate { return t.Name; });
                    tr.Read("net_class", delegate { return t.GetType().Name; });
                    tr.Read("type", delegate { return t.GetMCToolType(); });
                    tr.Read("id", delegate { return t.GetID().ToString(); });
                    tr.Read("tool_number", delegate { return t.ToolNumber; });
                    tr.Read("is_metric", delegate { return t.IsMetric; });
                    tr.Read("manufacturer_code", delegate { return t.MfgToolCode; });
                    tr.Read("manufacturer", delegate { return t.HasManufacturer() ? t.Manufacturer.Name : null; });
                    tr.Read("catalog_id", delegate { return t.CatalogID; });
                    tr.Read("tool_material", delegate { return t.HasToolMaterial() ? t.ToolMaterial.Name : null; });
                    tr.Read("overall_diameter", delegate { return t.OverallDiameter; });
                    tr.Read("corner_radius", delegate { return t.GetCornerRadius(); });
                    tr.Read("cutting_depth_flute_length", delegate { return t.CuttingDepth; });
                    tr.Read("shoulder_length", delegate { return t.ShoulderLength; });
                    tr.Read("overall_length", delegate { return t.OverallLength; });
                    tr.Read("true_physical_length", delegate { return t.TruePhysicalLength; });
                    tr.Read("is_adjusted_for_stickout", delegate { return t.IsAdjustedForStickout; });
                    tr.Read("arbor_shank_diameter", delegate { return t.ArborDiameter; });
                    tr.Read("shoulder_diameter", delegate { return t.ShoulderDiameter; });
                    tr.Read("neck_diameter", delegate { return t.NeckDiameter; });
                    tr.Read("taper_length", delegate { return t.TaperLength; });
                    tr.Read("flute_count", delegate { return t.FluteCount; });
                    tr.Read("helix_angle", delegate { return t.HelixAngle; });
                    tr.Read("chuck_comment", delegate { return t.Chuck; });
                    TlToolDrill drill = t as TlToolDrill;
                    if (drill != null)
                    {
                        tr.Read("drill_tip_angle", delegate { return drill.TipAngle; });
                        tr.Read("drill_shoulder_angle", delegate { return drill.ShoulderAngle; });
                    }
                    TlToolEndmill endmill = t as TlToolEndmill;
                    if (endmill != null)
                    {
                        tr.Read("endmill_tip_diameter", delegate { return endmill.TipDiameter; });
                        tr.Read("endmill_taper_angle", delegate { return endmill.TaperAngle; });
                        tr.Read("endmill_corner_type", delegate { return endmill.CornerType; });
                    }
                    return tr;
                });
            }
            return r;
        }

        // ------------------------------------------------------------------ transform-operation tests
        //
        // Transform operations carry cutting time but no tool, and the API has no call for
        // their source operations. Two indirect routes are tried here:
        //   1. Ask which operations use each tool (does a transform show up under its tools?).
        //   2. Have Mastercam write its setup-sheet data as XML with no dialog. That data has
        //      a time per tool and the full operation type names.

        private static int _setupSheetsWritten;

        [HandleProcessCorruptedStateExceptions]
        private static Rec OperationsByTool()
        {
            Log("operations by tool");
            Rec r = new Rec();
            r.Read("tools", delegate
            {
                List<object> outList = new List<object>();
                McTool[] tools = McSearch.GetTools();
                if (tools == null) return outList;
                foreach (McTool t in tools)
                {
                    McTool tool = t;
                    if (tool == null) continue;
                    Rec tr = new Rec();
                    tr.Read("slot", delegate { return tool.Slot; });
                    tr.Read("number", delegate { return tool.Number; });
                    tr.Read("name", delegate { return tool.Name; });
                    tr.Read("operation_ids", delegate
                    {
                        List<object> ids = new List<object>();
                        McOperation[] ops = McSearch.GetOperations(tool);
                        if (ops != null)
                        {
                            foreach (McOperation op in ops) { if (op != null) ids.Add(op.GetOperationID()); }
                        }
                        return ids;
                    });
                    outList.Add(tr);
                }
                return outList;
            });
            return r;
        }

        /// <summary>
        /// Runs Mastercam's setup sheet with no dialog, no images, no viewer and no PDF, so the
        /// only output is its XML data file, then copies that file next to the probe.
        /// </summary>
        [HandleProcessCorruptedStateExceptions]
        private static Rec SetupSheetTest(string baseDir, string partPath)
        {
            Log("setup sheet test");
            Rec r = new Rec();
            string outDir = Path.Combine(baseDir, SetupSheetDirName);
            Directory.CreateDirectory(outDir);
            string partName = Path.GetFileNameWithoutExtension(partPath);

            string shared = null;
            r.Read("shared_directory", delegate { shared = Mastercam.IO.SettingsManager.SharedDirectory; return shared; });
            r.Read("user_directory", delegate { return Mastercam.IO.SettingsManager.UserDirectory; });

            int machineGroups = 0;
            r.Read("machine_group_count", delegate
            {
                List<McGroup> groups = new List<McGroup>();
                McGroups.GetAllGroups(groups, true);
                machineGroups = groups.Count;
                return machineGroups;
            });
            if (machineGroups < 1)
            {
                r.Set("result", "NOT RUN: the part has no machine group");
                return r;
            }

            List<string> templates = new List<string>();
            if (!string.IsNullOrEmpty(shared))
            {
                string sst = Path.Combine(Path.Combine(Path.Combine(shared, "common"), "reports"), "SST");
                templates.Add(Path.Combine(sst, "Setup Sheet (MILL).rpx"));
            }
            // Version 3 showed the full path works; the bare names only caused extra pop-ups.
            if (templates.Count == 0) templates.Add("Setup Sheet (MILL).rpx");

            List<object> attempts = new List<object>();
            bool written = false;
            foreach (string template in templates)
            {
                if (written) break;
                string tpl = template;
                Rec a = new Rec();
                a.Set("template_argument", tpl);
                a.Read("template_is_an_existing_file", delegate { return File.Exists(tpl); });
                List<string> xmlFiles = new List<string>();
                bool ok = false;
                Log("setup sheet attempt: " + Path.GetFileName(tpl) + (Path.IsPathRooted(tpl) ? " (full path)" : " (name only)"));
                Stopwatch sw = Stopwatch.StartNew();
                a.Read("returned", delegate
                {
                    List<string> dialogItems = new List<string>();
                    for (int i = 0; i < 8; i++) dialogItems.Add("probe");
                    List<string> rpx = new List<string>();
                    for (int i = 0; i < machineGroups; i++) rpx.Add(tpl);
                    ok = Mastercam.Support.ReportManager.RunSetupSheetNoDialog(
                        ref dialogItems, ref rpx,
                        false,  // anyImages
                        false,  // opImages
                        false,  // colors
                        0,      // opViewMode
                        false,  // useViewer
                        false,  // writePDF
                        ref xmlFiles,
                        true);  // writeAllXmlData
                    return ok;
                });
                sw.Stop();
                a.Set("seconds", Math.Round(sw.Elapsed.TotalSeconds, 2));
                Log("setup sheet returned " + ok + " after " + sw.Elapsed.TotalSeconds.ToString("F1", CultureInfo.InvariantCulture) + " s, " + xmlFiles.Count + " xml file(s)");

                List<object> files = new List<object>();
                int n = 0;
                foreach (string x in xmlFiles)
                {
                    string xmlPath = x;
                    n++;
                    int index = n;
                    Rec fr = new Rec();
                    fr.Set("written_to", xmlPath);
                    bool exists = false;
                    fr.Read("exists", delegate { exists = !string.IsNullOrEmpty(xmlPath) && File.Exists(xmlPath); return exists; });
                    if (exists)
                    {
                        fr.Read("size_bytes", delegate { return new FileInfo(xmlPath).Length; });
                        fr.Read("copied_to", delegate
                        {
                            string dest = Path.Combine(outDir, partName + "__clean_ops_selected_" + index + ".xml");
                            File.Copy(xmlPath, dest, true);
                            written = true;
                            return Path.GetFileName(dest);
                        });
                    }
                    files.Add(fr);
                }
                a.Set("xml_files", files);
                attempts.Add(a);
            }
            if (written) _setupSheetsWritten++;
            r.Set("xml_written", written);
            r.Set("attempts", attempts);
            return r;
        }

        // ------------------------------------------------------------------ version 4 additions
        //
        // The setup sheet only covers SELECTED operations, and it stops with a pop-up when
        // out-of-date ones are selected. So: select exactly the up-to-date operations first.
        // Selection is changed in memory only; the part is never saved.

        private static bool _allowPosting;
        private static bool _postingDone;

        [HandleProcessCorruptedStateExceptions]
        private static Rec SelectCleanOperations()
        {
            Log("selecting up-to-date operations");
            Rec r = new Rec();
            r.Read("selected_before", delegate { int[] ids = McSearch.GetOperationIDs(false); return ids == null ? 0 : ids.Length; });
            r.Read("selection", delegate
            {
                McOperation[] ops = McSearch.GetOperations();
                List<McOperation> clean = new List<McOperation>();
                int dirty = 0;
                if (ops != null)
                {
                    foreach (McOperation op in ops)
                    {
                        if (op == null) continue;
                        if (op.Dirty) dirty++; else clean.Add(op);
                    }
                }
                McOpsManager.UnSelectAllOperations();
                if (clean.Count > 0) McOpsManager.SelectOperations(clean.ToArray());
                return "selected " + clean.Count + " up-to-date, left " + dirty + " out-of-date unselected";
            });
            r.Read("selected_after", delegate { int[] ids = McSearch.GetOperationIDs(false); return ids == null ? 0 : ids.Length; });
            return r;
        }

        /// <summary>
        /// Posts one up-to-date transform operation so its NC and NCI text can be inspected for
        /// tool changes. Returns null when the open part has no such operation. The user's
        /// existing scratch NCI file, if any, is copied aside first and put back afterwards.
        /// </summary>
        [HandleProcessCorruptedStateExceptions]
        private static Rec PostingTest(string baseDir, string partPath)
        {
            McOperation target = null;
            int targetId = -1;
            try
            {
                McOperation[] ops = McSearch.GetOperations();
                if (ops != null)
                {
                    foreach (McOperation op in ops)
                    {
                        if (op == null || op.Dirty) continue;
                        int id = op.GetOperationID();
                        McOpData data = McSearch.GetOperationData(id);
                        if (data != null && data.IsValid && data.TransformOp) { target = op; targetId = id; break; }
                    }
                }
            }
            catch (Exception ex) { NoteFailure("posting_test.find_transform", ex); }
            if (target == null) return null;

            Log("posting test on transform operation " + targetId);
            Rec r = new Rec();
            McOperation transformOp = target;
            string outDir = Path.Combine(baseDir, PostingDirName);
            Directory.CreateDirectory(outDir);
            string stem = Path.GetFileNameWithoutExtension(partPath) + "__transform_" + targetId;
            string ncPath = Path.Combine(outDir, stem + ".nc");
            r.Set("operation_id", targetId);
            r.Set("nc_requested_at", ncPath);
            r.Read("post_processor", delegate { return McOpsManager.PostName; });
            r.Read("nc_prompt_setting", delegate { return McOpsManager.NCPrompt; });

            string nciPath = null;
            r.Read("nci_path_on_operation", delegate { nciPath = transformOp.NCIName; return nciPath; });

            // Copy the user's existing scratch NCI aside so it can be put back unchanged.
            string backup = null;
            DateTime originalTime = DateTime.MinValue;
            bool nciExisted = false;
            r.Read("existing_nci_copied_aside", delegate
            {
                if (string.IsNullOrEmpty(nciPath) || !File.Exists(nciPath)) return false;
                nciExisted = true;
                originalTime = File.GetLastWriteTime(nciPath);
                backup = Path.Combine(outDir, "original_" + Path.GetFileName(nciPath) + ".bak");
                File.Copy(nciPath, backup, true);
                return true;
            });

            Stopwatch sw = Stopwatch.StartNew();
            r.Read("post_call", delegate
            {
                McOpsManager.PostOperations(new McOperation[] { transformOp }, ncPath, false, true, false);
                return "returned";
            });
            sw.Stop();
            r.Set("post_seconds", Math.Round(sw.Elapsed.TotalSeconds, 2));
            Log("posting returned after " + sw.Elapsed.TotalSeconds.ToString("F1", CultureInfo.InvariantCulture) + " s");

            r.Read("nc_file_written", delegate { return File.Exists(ncPath) ? (object)new FileInfo(ncPath).Length : false; });

            // Find the NCI the post wrote: at the operation's own NCI path, or next to the NC file.
            r.Read("nci_text_copied", delegate
            {
                List<string> candidates = new List<string>();
                candidates.Add(Path.ChangeExtension(ncPath, ".nci"));
                if (!string.IsNullOrEmpty(nciPath)) candidates.Add(nciPath);
                foreach (string c in candidates)
                {
                    if (!File.Exists(c)) continue;
                    bool isNew = !(nciExisted && string.Equals(c, nciPath, StringComparison.OrdinalIgnoreCase)) || File.GetLastWriteTime(c) != originalTime;
                    if (!isNew) continue;
                    string dest = Path.Combine(outDir, stem + ".nci.txt");
                    if (!string.Equals(c, dest, StringComparison.OrdinalIgnoreCase)) File.Copy(c, dest, true);
                    return "from " + c + " (" + new FileInfo(c).Length + " bytes)";
                }
                return "no new NCI file found";
            });

            // Put the user's NCI folder back the way it was.
            r.Read("nci_folder_restored", delegate
            {
                if (string.IsNullOrEmpty(nciPath)) return "nothing to restore";
                if (nciExisted)
                {
                    File.Copy(backup, nciPath, true);
                    File.SetLastWriteTime(nciPath, originalTime);
                    File.Delete(backup);
                    return "original NCI put back";
                }
                if (File.Exists(nciPath))
                {
                    File.Delete(nciPath);
                    return "NCI created by this test removed";
                }
                return "nothing to restore";
            });

            r.Read("files_in_posting_folder", delegate
            {
                List<object> names = new List<object>();
                foreach (string f in Directory.GetFiles(outDir)) names.Add(Path.GetFileName(f) + " (" + new FileInfo(f).Length + " bytes)");
                return names;
            });
            return r;
        }

        // ------------------------------------------------------------------ .tooldb output tests
        //
        // Version 1 showed that TlMgr.CopyObjects reports success but copies nothing, so both
        // test libraries came out valid and empty. This version tries every plausible route,
        // each into its own file, and reads every file back.

        private static string _tooldbDir;
        private static bool _combinedStarted;
        private static readonly List<string> _librariesWithTools = new List<string>();

        private sealed class CloneInfo
        {
            public string Part;
            public string Label;
            public TlAssembly Clone;
        }

        private static readonly List<CloneInfo> _clones = new List<CloneInfo>();

        private static void PrepareTooldbDir(string baseDir)
        {
            _tooldbDir = Path.Combine(baseDir, TooldbDirName);
            _librariesWithTools.Clear();
            _clones.Clear();
            _combinedStarted = false;
            Directory.CreateDirectory(_tooldbDir);
            // Clear out this probe's own test libraries from an earlier run.
            foreach (string p in Directory.GetFiles(_tooldbDir))
            {
                string ext = Path.GetExtension(p).ToLowerInvariant();
                if (ext == ".tooldb" || ext == ".tooldbbak") File.Delete(p);
            }
        }

        private static Rec ManagerStats(TlMgr m)
        {
            Rec r = new Rec();
            r.Read("Size", delegate { return m.Size(); });
            r.Read("IsEmpty", delegate { return m.IsEmpty(); });
            r.Read("assemblies", delegate { return m.GetAssemblies().Count; });
            r.Read("all_ids", delegate { return m.GetIDs().Count; });
            r.Read("assembly_ids", delegate { return m.GetAssemblyIDs().Count; });
            r.Read("tool_ids", delegate { return m.GetToolIDs().Count; });
            r.Read("holder_ids", delegate { return m.GetHolderIDs().Count; });
            return r;
        }

        [HandleProcessCorruptedStateExceptions]
        private static Rec ReadBack(string path)
        {
            Rec r = new Rec();
            string name = Path.GetFileName(path);
            r.Set("file", name);
            bool exists = File.Exists(path);
            r.Set("file_exists", exists);
            if (!exists) return r;
            r.Read("file_size_bytes", delegate { return new FileInfo(path).Length; });
            r.Read("contents", delegate
            {
                Rec c = new Rec();
                ToolLibrarySystem lib = new ToolLibrarySystem();
                bool open = lib.OpenLibrary(path, false);
                c.Set("OpenLibrary_returned", open);
                if (!open) return c;
                try
                {
                    int assemblyCount = 0;
                    int toolCount = 0;
                    c.Read("assemblies", delegate
                    {
                        List<TlAssembly> list = new List<TlAssembly>();
                        lib.GetAllTlAssemblies(list);
                        assemblyCount = list.Count;
                        List<object> outList = new List<object>();
                        foreach (TlAssembly a in list)
                        {
                            TlAssembly asm = a;
                            Rec ar = new Rec();
                            ar.Read("name", delegate { return asm.Name; });
                            ar.Read("tool", delegate { return asm.HasMainTool() ? asm.MainTool.Name : null; });
                            ar.Read("holder", delegate { return asm.HasMainHolder() ? asm.MainHolder.Name : null; });
                            ar.Read("holder_segments", delegate { return asm.HasMainHolder() ? (object)asm.MainHolder.GetSegments().Count : null; });
                            ar.Read("stickout", delegate { return asm.GetToolProjection(); });
                            outList.Add(ar);
                        }
                        return outList;
                    });
                    c.Set("assembly_count", assemblyCount);
                    c.Read("assembly_count_counting_bare_cutters", delegate { List<TlAssembly> l = new List<TlAssembly>(); lib.GetAllTlAssemblies(l, true); return l.Count; });
                    c.Read("mill_tool_count", delegate { List<TlToolMill> l = new List<TlToolMill>(); lib.GetAllTlToolMills(l); toolCount = l.Count; return l.Count; });
                    c.Read("holder_count", delegate { List<TlHolder> l = new List<TlHolder>(); lib.GetAllTlHolders(l); return l.Count; });
                    c.Read("all_item_count", delegate { List<TlObject> l = new List<TlObject>(); lib.GetAllItems(l); return l.Count; });
                    if (assemblyCount > 0) _librariesWithTools.Add(name + "  (" + assemblyCount + " tool assemblies)");
                    else if (toolCount > 0) _librariesWithTools.Add(name + "  (" + toolCount + " cutters, no holders)");
                }
                finally
                {
                    lib.CloseLibrary();
                }
                return c;
            });
            return r;
        }

        /// <summary>New library file, open it, run one way of adding to it, close it, read it back.</summary>
        [HandleProcessCorruptedStateExceptions]
        private static void DirectToLibrary(Rec parent, string code, Func<ToolLibrarySystem, object> add)
        {
            Log("tooldb " + code);
            Rec r = new Rec();
            string path = Path.Combine(_tooldbDir, code + ".tooldb");
            r.Read("CreateNewLibrary_returned", delegate { return ToolLibrarySystem.CreateNewLibrary(path); });
            ToolLibrarySystem lib = null;
            bool open = false;
            r.Read("OpenLibrary_returned", delegate { lib = new ToolLibrarySystem(); open = lib.OpenLibrary(path, true); return open; });
            if (open)
            {
                r.Read("add_returned", delegate { return add(lib); });
                r.Read("CloseLibrary", delegate { lib.CloseLibrary(); return "closed"; });
            }
            r.Set("read_back", ReadBack(path));
            parent.Set(code, r);
        }

        /// <summary>Writes one tool manager out by both routes: SaveAsTooldb, and a library's Add(manager).</summary>
        [HandleProcessCorruptedStateExceptions]
        private static void SaveManagerBothWays(Rec parent, string code, TlMgr m)
        {
            Log("tooldb " + code + "_SaveAs");
            string path = Path.Combine(_tooldbDir, code + "_SaveAs.tooldb");
            Rec s = new Rec();
            s.Read("SaveAsTooldb_returned", delegate { return m.SaveAsTooldb(path); });
            s.Set("read_back", ReadBack(path));
            parent.Set(code + "_SaveAs", s);
            DirectToLibrary(parent, code + "_LibAddMgr", delegate(ToolLibrarySystem lib) { return lib.Add(m); });
        }

        /// <summary>Fresh empty tool manager, fill it one way, report what it holds, write it out both ways.</summary>
        [HandleProcessCorruptedStateExceptions]
        private static void LocalManagerRoute(Rec parent, string code, Func<TlMgr, object> build)
        {
            Log("tooldb " + code);
            Rec r = new Rec();
            TlMgr m = null;
            r.Read("manager_created", delegate { m = new TlMgr(); return m != null; });
            if (m != null)
            {
                r.Read("build_returned", delegate { return build(m); });
                r.Set("manager_after", ManagerStats(m));
                SaveManagerBothWays(r, code, m);
            }
            parent.Set(code, r);
        }

        /// <summary>
        /// Takes one tool assembly (cutter + holder) from the open part and tries every route
        /// for getting it into a new .tooldb. Returns null when the part has no assembly.
        /// </summary>
        [HandleProcessCorruptedStateExceptions]
        private static Rec TooldbMatrix()
        {
            TlMgr db = null;
            List<TlAssembly> assemblies = null;
            try
            {
                db = TlServices.GetTlMgr();
                if (db != null) assemblies = db.GetAssemblies();
            }
            catch (Exception ex) { NoteFailure("tooldb_test.GetAssemblies", ex); }
            if (db == null || assemblies == null || assemblies.Count == 0) return null;

            TlAssembly chosen = null;
            foreach (TlAssembly a in assemblies)
            {
                try { if (a.HasMainTool() && a.HasMainHolder()) { chosen = a; break; } } catch (Exception) { }
            }
            if (chosen == null) chosen = assemblies[0];

            Log("tooldb matrix starting");
            Rec t = new Rec();
            TlAssembly source = chosen;
            TlMgr partMgr = db;
            t.Read("source_part", delegate { return Path.GetFileName(McFileManager.CurrentFileName); });
            t.Read("source_assembly_name", delegate { return source.Name; });
            t.Read("source_cutter_name", delegate { return source.HasMainTool() ? source.MainTool.Name : null; });
            t.Read("source_holder_name", delegate { return source.HasMainHolder() ? source.MainHolder.Name : null; });
            t.Read("source_stickout", delegate { return source.GetToolProjection(); });

            Guid id = Guid.Empty;
            t.Read("source_id", delegate { id = source.GetID(); return id.ToString(); });
            t.Read("part_manager_knows_this_id", delegate { return partMgr.DoesObjectExist(id); });
            t.Read("part_manager_says_it_is_an_assembly", delegate { return partMgr.IsAssembly(id); });
            t.Set("part_manager_stats", ManagerStats(partMgr));

            TlHolder holder = null;
            TlToolMill tool = null;
            t.Read("got_holder_object", delegate { holder = source.MainHolder; return holder != null; });
            t.Read("got_cutter_object", delegate { tool = source.GetMillTool(); return tool != null; });

            // --- routes that fill a fresh local tool manager, then write it out
            LocalManagerRoute(t, "L1_CopyObjects_by_id", delegate(TlMgr m) { return m.CopyObjects(partMgr, id); });
            LocalManagerRoute(t, "L2_Add_assembly", delegate(TlMgr m) { return m.Add(source); });
            LocalManagerRoute(t, "L3_Add_assembly_updateExisting", delegate(TlMgr m) { return m.Add(source, true); });
            LocalManagerRoute(t, "L4_Add_holder_cutter_assembly", delegate(TlMgr m)
            {
                if (holder == null || tool == null) return "SKIPPED: holder or cutter object was not available";
                bool h = m.Add(holder);
                bool c = m.Add(tool);
                bool a = m.Add(source);
                return "holder " + h + ", cutter " + c + ", assembly " + a;
            });
            LocalManagerRoute(t, "L5_Add_clone_of_assembly", delegate(TlMgr m) { return m.Add(source.Clone()); });
            LocalManagerRoute(t, "L6_Copy_whole_part_manager", delegate(TlMgr m) { return m.Copy(partMgr); });

            Log("tooldb L7_copy_constructor");
            Rec l7 = new Rec();
            TlMgr copy = null;
            l7.Read("manager_created", delegate { copy = new TlMgr(partMgr); return copy != null; });
            if (copy != null)
            {
                l7.Set("manager_after", ManagerStats(copy));
                SaveManagerBothWays(l7, "L7_copy_constructor", copy);
            }
            t.Set("L7_copy_constructor", l7);

            // --- the part's own tool manager, written out directly (writes a new file only)
            Rec l0 = new Rec();
            SaveManagerBothWays(l0, "L0_part_manager_itself", partMgr);
            t.Set("L0_part_manager_itself", l0);

            // --- routes that add straight into a new library, with no local manager
            DirectToLibrary(t, "D1_Add_assembly", delegate(ToolLibrarySystem lib) { return lib.Add((TlObject)source); });
            DirectToLibrary(t, "D2_Add_list_holder_cutter_assembly", delegate(ToolLibrarySystem lib)
            {
                if (holder == null || tool == null) return "SKIPPED: holder or cutter object was not available";
                List<TlObject> items = new List<TlObject>();
                items.Add(holder);
                items.Add(tool);
                items.Add(source);
                return lib.Add(items);
            });
            DirectToLibrary(t, "D3_Add_holder_then_cutter_then_assembly", delegate(ToolLibrarySystem lib)
            {
                if (holder == null || tool == null) return "SKIPPED: holder or cutter object was not available";
                bool h = lib.Add((TlObject)holder);
                bool c = lib.Add((TlObject)tool);
                bool a = lib.Add((TlObject)source);
                return "holder " + h + ", cutter " + c + ", assembly " + a;
            });
            DirectToLibrary(t, "D4_PerformBatchChanges", delegate(ToolLibrarySystem lib)
            {
                List<TlObject> add = new List<TlObject>();
                if (holder != null) add.Add(holder);
                if (tool != null) add.Add(tool);
                add.Add(source);
                return lib.PerformBatchChanges(add, new List<TlObject>(), new List<TlObject>());
            });
            DirectToLibrary(t, "D5_Add_clone_of_assembly", delegate(ToolLibrarySystem lib) { return lib.Add((TlObject)source.Clone()); });
            DirectToLibrary(t, "D6_Add_cutter_only", delegate(ToolLibrarySystem lib)
            {
                if (tool == null) return "SKIPPED: cutter object was not available";
                return lib.Add((TlObject)tool);
            });
            Log("tooldb matrix done");
            return t;
        }

        /// <summary>
        /// Adds every tool assembly of the open part to two shared libraries that build up across
        /// all the parts: one via Add(manager), one via Add(assembly) one at a time. Shows whether
        /// tools from several programs can be gathered into one library, and what happens to repeats.
        /// </summary>
        [HandleProcessCorruptedStateExceptions]
        private static Rec CombinedAdd()
        {
            Log("combined library add");
            Rec r = new Rec();
            TlMgr db = null;
            List<TlAssembly> assemblies = new List<TlAssembly>();
            r.Read("assemblies_in_part", delegate
            {
                db = TlServices.GetTlMgr();
                if (db != null) assemblies.AddRange(db.GetAssemblies());
                return assemblies.Count;
            });
            if (db == null) return r;
            TlMgr partMgr = db;
            string pathMgr = Path.Combine(_tooldbDir, "combined_AddMgr.tooldb");
            string pathEach = Path.Combine(_tooldbDir, "combined_AddEach.tooldb");
            if (!_combinedStarted)
            {
                _combinedStarted = true;
                r.Read("created_combined_AddMgr", delegate { return ToolLibrarySystem.CreateNewLibrary(pathMgr); });
                r.Read("created_combined_AddEach", delegate { return ToolLibrarySystem.CreateNewLibrary(pathEach); });
            }
            r.Read("AddMgr_returned", delegate
            {
                ToolLibrarySystem lib = new ToolLibrarySystem();
                if (!lib.OpenLibrary(pathMgr, false)) return "could not open the library";
                try { return lib.Add(partMgr); }
                finally { lib.CloseLibrary(); }
            });
            r.Read("AddEach_accepted", delegate
            {
                ToolLibrarySystem lib = new ToolLibrarySystem();
                if (!lib.OpenLibrary(pathEach, false)) return "could not open the library";
                int accepted = 0;
                try
                {
                    foreach (TlAssembly a in assemblies) { if (lib.Add((TlObject)a)) accepted++; }
                }
                finally { lib.CloseLibrary(); }
                return accepted + " of " + assemblies.Count;
            });
            return r;
        }

        private static Rec CombinedReadBack()
        {
            Log("combined library read-back");
            Rec r = new Rec();
            if (_tooldbDir == null || !_combinedStarted) { r.Set("result", "NOT RUN: no part was opened"); return r; }
            r.Set("combined_AddMgr", ReadBack(Path.Combine(_tooldbDir, "combined_AddMgr.tooldb")));
            r.Set("combined_AddEach", ReadBack(Path.Combine(_tooldbDir, "combined_AddEach.tooldb")));
            return r;
        }

        /// <summary>Keeps a deep copy of each tool assembly so tools from different parts can be compared later.</summary>
        [HandleProcessCorruptedStateExceptions]
        private static void CollectClones(string partName)
        {
            try
            {
                TlMgr db = TlServices.GetTlMgr();
                if (db == null) return;
                foreach (TlAssembly a in db.GetAssemblies())
                {
                    string tool = "?";
                    string holder = "?";
                    string stick = "?";
                    try { tool = a.HasMainTool() ? a.MainTool.Name : "(no cutter)"; } catch (Exception) { }
                    try { holder = a.HasMainHolder() ? a.MainHolder.Name : "(no holder)"; } catch (Exception) { }
                    try { stick = a.GetToolProjection().ToString("0.####", CultureInfo.InvariantCulture); } catch (Exception) { }
                    CloneInfo ci = new CloneInfo();
                    ci.Part = partName;
                    ci.Label = tool + " | " + holder + " | stickout " + stick;
                    ci.Clone = a.Clone();
                    _clones.Add(ci);
                }
            }
            catch (Exception ex) { NoteFailure("cross_part.Clone", ex); }
        }

        /// <summary>Asks Mastercam's own "is this a duplicate" test about tools from different parts.</summary>
        [HandleProcessCorruptedStateExceptions]
        private static Rec CrossPartSimilarity()
        {
            Log("cross-part similarity over " + _clones.Count + " assemblies");
            Rec r = new Rec();
            r.Set("assemblies_kept", _clones.Count);
            r.Read("comparison", delegate
            {
                int compared = 0;
                List<object> sameAssembly = new List<object>();
                List<object> sameCutterOnly = new List<object>();
                for (int i = 0; i < _clones.Count; i++)
                {
                    for (int j = i + 1; j < _clones.Count; j++)
                    {
                        CloneInfo x = _clones[i];
                        CloneInfo y = _clones[j];
                        if (x.Part == y.Part || x.Clone == null || y.Clone == null) continue;
                        compared++;
                        string pair = x.Part + ": " + x.Label + "   ==   " + y.Part + ": " + y.Label;
                        if (x.Clone.IsSimilar(y.Clone)) { sameAssembly.Add(pair); continue; }
                        if (x.Clone.HasMainTool() && y.Clone.HasMainTool() && x.Clone.MainTool.IsSimilar(y.Clone.MainTool)) sameCutterOnly.Add(pair);
                    }
                }
                Rec c = new Rec();
                c.Set("pairs_compared", compared);
                c.Set("same_cutter_and_holder_and_stickout_per_Mastercam", sameAssembly);
                c.Set("same_cutter_but_assembly_differs", sameCutterOnly);
                return c;
            });
            Log("cross-part similarity done");
            return r;
        }
    }

    /// <summary>The class Mastercam looks for when the DLL is chosen in Run Add-In.</summary>
    public class HarvestProbe : NetHook3App
    {
        public override MCamReturn Run(int param)
        {
            Probe.Run();
            return MCamReturn.NoErrors;
        }
    }
}
