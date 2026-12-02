// Sanitizer.exe — native desktop shell for the packaged (MSIX) build.
//
// Responsibilities:
//   1. Launch the embedded Python engine (serve.py) with pythonw (no console),
//      on a free loopback port passed via SANITIZER_PORT.
//   2. Host that local web UI in a WebView2 window.
//   3. Shut the engine down when the window closes.
//
// Compiled by packaging\build.ps1 with the .NET Framework csc against
// WebView2 (Core + WinForms), System.Windows.Forms and System.Drawing.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using Microsoft.Win32;

namespace Sanitizer
{
    internal static class Program
    {
        private static Process _backend;

        [STAThread]
        private static void Main()
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            string baseDir = AppDomain.CurrentDomain.BaseDirectory;
            int port = FindFreePort(8765);

            if (!StartBackend(baseDir, port))
                return;

            Application.ApplicationExit += (s, e) => StopBackend();
            try
            {
                Application.Run(new MainForm("http://127.0.0.1:" + port));
            }
            finally
            {
                StopBackend();
            }
        }

        private static bool StartBackend(string baseDir, int port)
        {
            string pyw = Path.Combine(baseDir, "python", "pythonw.exe");
            string py = Path.Combine(baseDir, "python", "python.exe");
            string exe = File.Exists(pyw) ? pyw : py;
            string appDir = Path.Combine(baseDir, "app");
            string serve = Path.Combine(appDir, "serve.py");

            if (!File.Exists(exe) || !File.Exists(serve))
            {
                MessageBox.Show(
                    "Sanitizer's engine files are missing from the install.",
                    "Sanitizer", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return false;
            }

            try
            {
                var psi = new ProcessStartInfo
                {
                    FileName = exe,
                    Arguments = "\"" + serve + "\"",
                    WorkingDirectory = appDir,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                };
                psi.EnvironmentVariables["SANITIZER_PORT"] = port.ToString();
                _backend = Process.Start(psi);
                return true;
            }
            catch (Exception ex)
            {
                MessageBox.Show("Could not start the Sanitizer engine:\n\n" + ex.Message,
                    "Sanitizer", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return false;
            }
        }

        private static void StopBackend()
        {
            try
            {
                if (_backend != null && !_backend.HasExited)
                    _backend.Kill();
            }
            catch { /* best effort */ }
        }

        // Prefer the configured port; fall back to an OS-assigned free one.
        private static int FindFreePort(int preferred)
        {
            try
            {
                var l = new TcpListener(IPAddress.Loopback, preferred);
                l.Start();
                l.Stop();
                return preferred;
            }
            catch
            {
                var l = new TcpListener(IPAddress.Loopback, 0);
                l.Start();
                int p = ((IPEndPoint)l.LocalEndpoint).Port;
                l.Stop();
                return p;
            }
        }
    }

    internal sealed class MainForm : Form
    {
        private readonly WebView2 _web;
        private readonly string _url;
        // "system" follows the Windows app theme; "light"/"dark" is the
        // choice made in the app's own Settings (sent by the page).
        private string _theme = "system";

        [DllImport("dwmapi.dll")]
        private static extern int DwmSetWindowAttribute(
            IntPtr hwnd, int attr, ref int value, int size);

        private static bool SystemIsDark()
        {
            try
            {
                using (var k = Registry.CurrentUser.OpenSubKey(
                    @"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"))
                {
                    object v = k == null ? null : k.GetValue("AppsUseLightTheme");
                    return v is int && (int)v == 0;
                }
            }
            catch { return false; }
        }

        // Paint the window's own title bar (drawn by Windows, outside the
        // page) dark or light so it matches the app.
        private void ApplyTitleBarTheme()
        {
            if (!IsHandleCreated) return;
            bool dark = _theme == "dark" || (_theme != "light" && SystemIsDark());
            int on = dark ? 1 : 0;
            try
            {
                // 20 = DWMWA_USE_IMMERSIVE_DARK_MODE (Windows 10 2004+ / 11);
                // 19 is the same switch on older Windows 10 builds.
                if (DwmSetWindowAttribute(Handle, 20, ref on, sizeof(int)) != 0)
                    DwmSetWindowAttribute(Handle, 19, ref on, sizeof(int));
            }
            catch { /* older Windows: title bar stays as the system draws it */ }
            BackColor = dark ? Color.FromArgb(13, 17, 23) : Color.White;
            try { _web.DefaultBackgroundColor = BackColor; } catch { }
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            ApplyTitleBarTheme();
        }

        private void OnSystemPreferenceChanged(object sender, UserPreferenceChangedEventArgs e)
        {
            try { BeginInvoke((MethodInvoker)ApplyTitleBarTheme); } catch { }
        }

        protected override void OnFormClosed(FormClosedEventArgs e)
        {
            SystemEvents.UserPreferenceChanged -= OnSystemPreferenceChanged;
            base.OnFormClosed(e);
        }

        public MainForm(string url)
        {
            _url = url;
            Text = "Sanitizer";
            Width = 1200;
            Height = 820;
            StartPosition = FormStartPosition.CenterScreen;

            try
            {
                string ico = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "sanitizer.ico");
                if (File.Exists(ico))
                    Icon = new Icon(ico);
            }
            catch { /* icon optional */ }

            _web = new WebView2 { Dock = DockStyle.Fill };
            Controls.Add(_web);
            Shown += OnShown;
            SystemEvents.UserPreferenceChanged += OnSystemPreferenceChanged;
        }

        private async void OnShown(object sender, EventArgs e)
        {
            // The MSIX install dir is read-only; WebView2 needs a writable
            // user-data folder, so point it at LocalAppData.
            string udf = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Sanitizer", "webview2");
            try { Directory.CreateDirectory(udf); } catch { }

            try
            {
                var env = await CoreWebView2Environment.CreateAsync(null, udf, null);
                await _web.EnsureCoreWebView2Async(env);
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "The Microsoft Edge WebView2 Runtime is required to run Sanitizer.\n\n" + ex.Message,
                    "Sanitizer", MessageBoxButtons.OK, MessageBoxIcon.Error);
                Close();
                return;
            }

            // the page tells us which theme its Settings picked
            _web.CoreWebView2.WebMessageReceived += (s, a) =>
            {
                try
                {
                    string m = a.TryGetWebMessageAsString();
                    if (m != null && m.StartsWith("theme:"))
                    {
                        string t = m.Substring(6);
                        _theme = (t == "dark" || t == "light") ? t : "system";
                        ApplyTitleBarTheme();
                    }
                }
                catch { }
            };

            await WaitForServer(_url, 60);
            _web.CoreWebView2.Navigate(_url);
        }

        // Poll until the engine accepts connections, so we don't flash an error page.
        private static async Task WaitForServer(string url, int tries)
        {
            var uri = new Uri(url);
            for (int i = 0; i < tries; i++)
            {
                try
                {
                    using (var c = new TcpClient())
                    {
                        var connect = c.ConnectAsync(uri.Host, uri.Port);
                        var done = await Task.WhenAny(connect, Task.Delay(500));
                        if (done == connect && c.Connected)
                            return;
                    }
                }
                catch { /* not up yet */ }
                await Task.Delay(300);
            }
        }
    }
}
