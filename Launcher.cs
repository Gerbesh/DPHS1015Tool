using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;
using System.Windows.Forms;

[assembly: AssemblyTitle("DPHS1015Tool")]
[assembly: AssemblyVersion("0.1.0.0")]
[assembly: AssemblyFileVersion("0.1.0.0")]

internal static class Launcher
{
#if PROBE
    private const string Product = "DPHS1015Probe";
    private const string Script = "probe_dongle.py";
    private const string Interpreter = "python.exe";
#else
    private const string Product = "DPHS1015Tool";
    private const string Script = "dphs1015tool.py";
    private const string Interpreter = "pythonw.exe";
#endif

    [STAThread]
    private static int Main(string[] args)
    {
        string localData = Environment.GetEnvironmentVariable("LOCALAPPDATA")
            ?? Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string runtime = Path.Combine(localData, "DPHS1015Tool", "runtime-v1");
        string python = Path.Combine(runtime, "Scripts", Interpreter);
        string installed = Path.Combine(runtime, "setup-complete");
        try
        {
            if (args.Length == 1 && args[0] == "--setup")
            {
                Setup(runtime, installed);
                Show("Setup complete. Run " + Product + ".exe to start.", false);
                return 0;
            }
            if (!File.Exists(installed) || !File.Exists(python))
            {
                throw new InvalidOperationException(
                    "Install Python 3.12 (64-bit) with its Windows launcher, then run "
                    + Product + ".exe --setup in PowerShell.");
            }

            return RunWithResources((folder) =>
            {
                Extract(Script, folder);
#if !PROBE
                Extract("Main.qml", folder);
#endif
                var command = new string[args.Length + 3];
                command[0] = "-I";
                command[1] = "-B";
                command[2] = Path.Combine(folder, Script);
                Array.Copy(args, 0, command, 3, args.Length);
                int result = Run(python, folder, command);
#if !PROBE
                if (result != 0)
                    Show("The monitor exited with code " + result
                        + ". See %LOCALAPPDATA%\\DPHS1015Tool\\diagnostics.log.", true);
#endif
                return result;
            });
        }
        catch (Exception error)
        {
            Show(error.Message, true);
            return 1;
        }
    }

    private static void Setup(string runtime, string installed)
    {
        Directory.CreateDirectory(runtime);
        using (File.Open(Path.Combine(runtime, "setup.lock"), FileMode.OpenOrCreate,
                         FileAccess.ReadWrite, FileShare.None))
        {
            if (File.Exists(installed))
                File.Delete(installed);
            string python = Path.Combine(runtime, "Scripts", "python.exe");
            RunWithResources((folder) =>
            {
                if (!File.Exists(python))
                {
                    string launcher = FindPythonLauncher();
                    if (Run(launcher, folder, "-3.12-64", "-I", "-m", "venv", runtime) != 0)
                        throw new InvalidOperationException("Could not create the Python 3.12 (64-bit) environment.");
                }

                Extract("runtime-requirements.txt", folder);
                if (Run(python, folder, "-I", "-m", "pip", "--isolated", "install",
                        "--disable-pip-version-check", "-r",
                        Path.Combine(folder, "runtime-requirements.txt")) != 0)
                    throw new InvalidOperationException("Could not install the runtime packages. Check the pip output.");
                if (Run(python, folder, "-I", "-c", "import hid; from PySide6 import QtQml, QtWidgets") != 0)
                    throw new InvalidOperationException("The runtime packages could not be loaded.");
                return 0;
            });
            File.WriteAllText(installed, Product);
        }
    }

    private static string FindPythonLauncher()
    {
        string[] locations = {
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                         "Programs", "Python", "Launcher", "py.exe"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "py.exe")
        };
        foreach (string location in locations)
            if (File.Exists(location))
                return location;
        throw new FileNotFoundException("Install Python 3.12 (64-bit) from python.org with the Windows launcher.");
    }

    private static int Run(string executable, string folder, params string[] args)
    {
        var start = new ProcessStartInfo(executable, string.Join(" ", Array.ConvertAll(args, QuoteArgument)));
        start.WorkingDirectory = folder;
        start.UseShellExecute = false;
#if !PROBE
        start.EnvironmentVariables["DPHS1015TOOL_LAUNCHER"] = Assembly.GetExecutingAssembly().Location;
#endif
        using (Process child = Process.Start(start))
        {
            child.WaitForExit();
            return child.ExitCode;
        }
    }

    private static string QuoteArgument(string argument)
    {
        if (argument.Length > 0 && argument.IndexOfAny(new[] { ' ', '\t', '\r', '\n', '"' }) < 0)
            return argument;
        var quoted = new StringBuilder("\"");
        int slashes = 0;
        foreach (char character in argument)
        {
            if (character == '\\')
            {
                slashes++;
                continue;
            }
            quoted.Append('\\', character == '"' ? slashes * 2 + 1 : slashes);
            quoted.Append(character);
            slashes = 0;
        }
        quoted.Append('\\', slashes * 2);
        return quoted.Append('"').ToString();
    }

    private static void Extract(string name, string folder)
    {
        using (Stream resource = Assembly.GetExecutingAssembly().GetManifestResourceStream(name))
        using (FileStream output = File.Create(Path.Combine(folder, name)))
            resource.CopyTo(output);
    }

    private static int RunWithResources(Func<string, int> action)
    {
        string folder = Path.Combine(Path.GetTempPath(), "DPHS1015Tool-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(folder);
        try
        {
            return action(folder);
        }
        finally
        {
            foreach (string file in Directory.EnumerateFiles(folder))
                File.Delete(file);
            Directory.Delete(folder);
        }
    }

    private static void Show(string message, bool error)
    {
#if PROBE
        (error ? Console.Error : Console.Out).WriteLine(message);
#else
        MessageBox.Show(message, Product, MessageBoxButtons.OK,
                        error ? MessageBoxIcon.Error : MessageBoxIcon.Information);
#endif
    }
}
