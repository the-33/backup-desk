// GPL-3.0-only. Uses the Windows-provided .NET Framework, not the VC runtime.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Web.Script.Serialization;

internal static class RuntimeLauncher {
    private static readonly string[] Names = {"msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "vcruntime140.dll", "vcruntime140_1.dll"};
    private static readonly string App = AppDomain.CurrentDomain.BaseDirectory;
    private static readonly string Root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "BackupDesk");
    private static void Log(string message) {
        try { Directory.CreateDirectory(Root); File.AppendAllText(Path.Combine(Root,"runtime-launcher.log"), DateTimeOffset.UtcNow.ToString("o")+" "+message+Environment.NewLine); } catch { }
    }
    // Quote Windows command line arguments, including trailing backslashes and quotes.
    private static string Quote(string s) {
        var b = new StringBuilder("\""); int slash = 0;
        foreach (char c in s) {
            if (c == '\\') { slash++; continue; }
            b.Append('\\', c == '"' ? 2*slash+1 : slash); slash=0; b.Append(c);
        }
        b.Append('\\',2*slash); b.Append('"'); return b.ToString();
    }
    private static bool Ready() {
        var json = new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(File.ReadAllText(Path.Combine(App,"RUNTIME-REQUIREMENTS.json")));
        var files = (Dictionary<string,object>)json["required_files"];
        if (files.Count != Names.Length || !Environment.Is64BitProcess) throw new InvalidDataException("Invalid requirements or architecture");
        var required = new Dictionary<string,Version>();
        foreach (string name in Names) {
            var v = Version.Parse((string)files[name]);
            if (v.Major != 14 || v.Build < 0 || v.Revision < 0) throw new InvalidDataException("Invalid version");
            required.Add(name,v);
        }
        foreach (string name in Names) {
            string path=Path.Combine(Environment.SystemDirectory,name);
            if (!File.Exists(path)) return false;
            var f=FileVersionInfo.GetVersionInfo(path);
            if (new Version(f.FileMajorPart,f.FileMinorPart,f.FileBuildPart,f.FilePrivatePart)<required[name]) return false;
        }
        return true;
    }
    private static void AtomicWrite(string target, string content) {
        string temporary=target+"."+Guid.NewGuid().ToString("N")+".tmp";
        try {
            File.WriteAllText(temporary,content,new UTF8Encoding(false));
            if(File.Exists(target)) File.Replace(temporary,target,null); else File.Move(temporary,target);
        } finally { if(File.Exists(temporary)) File.Delete(temporary); }
    }
    private static void PauseLegacyUpdates(string work) {
        if(!String.Equals(Path.GetFullPath(App).TrimEnd('\\'),Path.Combine(Root,"App"),StringComparison.OrdinalIgnoreCase)) return;
        string settings=Path.Combine(Root,"updates.json");
        var serializer=new JavaScriptSerializer();
        bool existed=File.Exists(settings);
        string original=existed?File.ReadAllText(settings):"{}";
        var values=serializer.Deserialize<Dictionary<string,object>>(original);
        object enabled;
        if(values.TryGetValue("enabled",out enabled) && enabled is bool && !(bool)enabled) return;
        values["enabled"]=false;
        string paused=serializer.Serialize(values);
        File.WriteAllText(Path.Combine(work,"updates-original.json"),original,new UTF8Encoding(false));
        File.WriteAllText(Path.Combine(work,"updates-paused.json"),paused,new UTF8Encoding(false));
        if(!existed) File.WriteAllText(Path.Combine(work,"updates-was-absent"),"");
        AtomicWrite(settings,paused);
        Log("Temporarily paused automatic updates during legacy runtime transition");
    }
    private static void DeferPrerequisite() {
        Directory.CreateDirectory(Root);
        // Never start repeated elevation requests automatically after a cancelled attempt.
        string work=Path.Combine(Root,"runtime-bootstrap-"+Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(work);
        try {
            foreach(string name in new[]{"ensure-runtime.ps1","check-runtime.ps1","RUNTIME-REQUIREMENTS.json"}) File.Copy(Path.Combine(App,name),Path.Combine(work,name));
            string version=File.ReadAllText(Path.Combine(App,"VERSION")).Trim();
            PauseLegacyUpdates(work);
            string ps=Path.Combine(Environment.SystemDirectory,@"WindowsPowerShell\v1.0\powershell.exe");
            var args=new[]{"-NoProfile","-NonInteractive","-ExecutionPolicy","Bypass","-File",Path.Combine(work,"ensure-runtime.ps1"),"-Deferred","-ApplicationRoot",Path.GetFullPath(App).TrimEnd('\\'),"-ExpectedVersion",version};
            // Working directory and every script lie outside App so legacy rollback can rename it.
            // A cooldown attempt still needs the detached task to explain the paused updates.
            using(var child=Process.Start(new ProcessStartInfo(ps,string.Join(" ",args.Select(Quote))) { UseShellExecute=false, CreateNoWindow=true, WorkingDirectory=work })) { if(child==null) throw new IOException("Could not start runtime provisioning"); }
        } catch { Log("Prerequisite bootstrap failed; inspect "+work); throw; }
    }
    // Separate trace for unattended distribution tests. The GUI process writes
    // its own trace; production launches do not create this file.
    private static void SmokeTrace(string path, string message) {
        if (String.IsNullOrEmpty(path)) return;
        try { File.AppendAllText(path+".launcher",message+Environment.NewLine,new UTF8Encoding(false)); } catch { }
    }
    [STAThread]
    private static int Main(string[] args) {
        string trace=args.Contains("--distribution-smoke-test")?Environment.GetEnvironmentVariable("BACKUP_DESK_SMOKE_LOG"):null;
        try {
            SmokeTrace(trace,"CLR launcher entered; checking runtime");
            bool ready=Ready();
            SmokeTrace(trace,"Runtime ready: "+ready);
            if(args.Contains("--runtime-check-only")) return ready?0:42;
            if(!ready) {
                // The old updater waits just five seconds for a failed startup. Exit quickly so it restores the prior App.
                // The separate prerequisite task continues, and the next old-updater poll can retry the update.
                if(!args.Contains("--distribution-smoke-test")) DeferPrerequisite();
                Log("Runtime missing; returning early for legacy updater rollback"); return 42;
            }
            var info=new ProcessStartInfo(Path.Combine(App,"BackupDesk-core.exe"),string.Join(" ",args.Select(Quote))) { UseShellExecute=false, WorkingDirectory=App };
            SmokeTrace(trace,"Starting frozen core");
            using(var core=Process.Start(info)) {
                if(core==null) return 1;
                SmokeTrace(trace,"Waiting for core PID "+core.Id);
                core.WaitForExit();
                SmokeTrace(trace,"Core exit code: "+core.ExitCode);
                return core.ExitCode;
            }
        } catch(Exception ex) { SmokeTrace(trace,ex.ToString()); Log(ex.ToString()); return 1; }
    }
}
