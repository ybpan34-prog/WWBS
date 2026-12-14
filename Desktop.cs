using System;
using System.Drawing;
using System.Threading;
using System.Windows.Forms;
using System.Runtime.InteropServices;
[ComImport, Guid("302D8188-0052-4807-806A-362B628F9AC5"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface Extended {
    void Put([MarshalAs(UnmanagedType.BStr)] string name,[In, MarshalAs(UnmanagedType.Struct)] ref object value);
}
class Desktop : AxHost {
    Desktop():base("A0C63C30-F08D-4AB4-907C-34905D770C7D"){}
    [DllImport("wtsapi32.dll",SetLastError=true)] static extern bool WTSEnableChildSessions(bool enabled);
    [DllImport("wtsapi32.dll",SetLastError=true)] static extern bool WTSGetChildSessionId(out uint id);
    [DllImport("wtsapi32.dll",SetLastError=true)] static extern bool WTSIsChildSessionsEnabled(out bool enabled);
    [DllImport("dwmapi.dll")]
    static extern int DwmSetWindowAttribute(IntPtr window,int attribute,ref int value,int size);
    static void FrameColor(IntPtr window,int attribute,Color color){
        int value=ColorTranslator.ToWin32(color);
        DwmSetWindowAttribute(window,attribute,ref value,4);
    }
    [DllImport("wtsapi32.dll",SetLastError=true)]
    static extern bool WTSQuerySessionInformationW(IntPtr server,uint session,int field,out IntPtr data,out int bytes);
    [DllImport("wtsapi32.dll")] static extern void WTSFreeMemory(IntPtr data);
    static bool IsDisconnected(uint session){
        IntPtr data;
        int bytes;
        // WTSConnectState = 8, WTSDisconnected = 4
        if(!WTSQuerySessionInformationW(IntPtr.Zero,session,8,out data,out bytes))
            throw new System.ComponentModel.Win32Exception();
        try{return bytes>=4 && Marshal.ReadInt32(data)==4;}
        finally{WTSFreeMemory(data);}
    }
    [STAThread] static int Main(string[] args){
        bool check=args.Length>0 && args[0]=="--check";
        try{
            Application.EnableVisualStyles();
            bool first;
            using(var restore=new EventWaitHandle(false,EventResetMode.AutoReset,check?"WWBSDesktopCheckRestore":"WWBSDesktopRestore"))
            using(var mutex=new Mutex(true,check?"WWBSDesktopCheck":"WWBSDesktop",out first)){
                if(!first){restore.Set();return 0;}
                string[] colors=args.Length==7 ? args : new[]{"#0a1117","#101a22","#15232c","#31515c","#edf4f4","#9ab0b5","#42c8dc"};
                Color[] theme=Array.ConvertAll(colors, ColorTranslator.FromHtml);
                using(var stream=typeof(Desktop).Assembly.GetManifestResourceStream("wwbs.ico"))
                using(var logo=new Icon(stream))
                using(var form=new Form{Icon=logo,BackColor=theme[0],ForeColor=theme[4],Text="WWBS 桌面分身",ClientSize=new Size(1280,760),MinimumSize=new Size(640,400)})
                using(var menu=new ContextMenuStrip{ShowImageMargin=false})
                using(var tray=new NotifyIcon{Icon=logo,Text="WWBS 桌面分身",ContextMenuStrip=menu}){
                    var r=new Desktop{Dock=DockStyle.Fill};
                    var bar=new FlowLayoutPanel{Dock=DockStyle.Top,Height=46,Padding=new Padding(9,5,0,0),BackColor=theme[1],WrapContents=false};
                    var hide=new Button{Text="隐藏到托盘",AutoSize=true,FlatStyle=FlatStyle.Flat,
                        BackColor=theme[2],ForeColor=theme[4],Padding=new Padding(7,2,7,2)};
                    hide.FlatAppearance.BorderColor=theme[3];
                    hide.MouseEnter+=(s,e)=>hide.ForeColor=theme[6];
                    hide.MouseLeave+=(s,e)=>hide.ForeColor=theme[4];
                    bar.Controls.Add(hide);
                    bar.Controls.Add(new Label{ForeColor=theme[5],Text="在分身内打开鸣潮和 WWBS。双击托盘图标恢复窗口，右键打开菜单。",AutoSize=true,Padding=new Padding(8,9,0,0)});
                    form.Controls.Add(r);form.Controls.Add(bar);
                    form.CreateControl();var handle=form.Handle;r.CreateControl();var axHandle=r.Handle;
                    int dark=theme[0].GetBrightness()<0.5f ? 1 : 0;
                    DwmSetWindowAttribute(handle,20,ref dark,4);
                    FrameColor(handle,34,theme[3]);
                    FrameColor(handle,35,theme[0]);
                    FrameColor(handle,36,theme[4]);
                    dynamic client=r.GetOcx();
                    client.Server="localhost";
                    client.DesktopWidth=1920;
                    client.DesktopHeight=1080;
                    client.ColorDepth=32;
                    client.ConnectingText="正在连接 WWBS 桌面分身…";
                    client.DisconnectedText="分身连接已断开";
                    dynamic keyboard=client.SecuredSettings2;
                    keyboard.KeyboardHookMode=1;
                    dynamic settings=client.AdvancedSettings7;
                    settings.EnableWindowsKey=1;
                    settings.RDPPort=(int)Microsoft.Win32.Registry.GetValue(
                        @"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Control\Terminal Server\WinStations\RDP-Tcp","PortNumber",3389);
                    settings.EnableCredSspSupport=true;
                    settings.SmartSizing=true;
                    object yes=true;
                    ((Extended)client).Put("ConnectToChildSession",ref yes);
                    uint id;
                    bool found=WTSGetChildSessionId(out id);
                    int error=Marshal.GetLastWin32Error();
                    if(!found && error!=1168)throw new System.ComponentModel.Win32Exception(error);
                    bool enabled;
                    if(!WTSIsChildSessionsEnabled(out enabled))throw new System.ComponentModel.Win32Exception();
                    hide.Click+=(s,e)=>{tray.Visible=true;form.Hide();};
                    Action show=()=>{
                        form.Show();
                        if(form.WindowState==FormWindowState.Minimized)form.WindowState=FormWindowState.Normal;
                        form.Activate();
                        tray.Visible=false;
                    };
                    tray.MouseDoubleClick+=(s,e)=>{if(e.Button==MouseButtons.Left)show();};
                    menu.Items.Add("显示分身",null,(s,e)=>show());
                    menu.Items.Add(new ToolStripSeparator());
                    menu.Items.Add("断开并退出",null,(s,e)=>form.Close());
                    if(check){
                        if((int)keyboard.KeyboardHookMode!=1)return 3;
                        if(tray.Text!="WWBS 桌面分身" || tray.ContextMenuStrip.Items.Count!=3)return 2;
                        return 0;
                    }
                    bool reconnect=found && id!=uint.MaxValue && id!=0;
                    if(reconnect && !IsDisconnected(id))
                        throw new Exception("分身正在使用或登录中，请从原窗口恢复，避免中断任务。");
                    if(!enabled){
                        if(MessageBox.Show("是否启用 Windows 本机子会话功能？该设置会保留。","WWBS",MessageBoxButtons.YesNo)!=DialogResult.Yes)return 0;
                        if(!WTSEnableChildSessions(true))throw new System.ComponentModel.Win32Exception();
                    }
                    var poll=new System.Windows.Forms.Timer{Interval=300};
                    poll.Tick+=(s,e)=>{
                        if(restore.WaitOne(0)){
                            show();
                            if(client.Connected==0){
                                try{
                                    uint existing;
                                    bool hasChild=WTSGetChildSessionId(out existing);
                                    int code=Marshal.GetLastWin32Error();
                                    if(!hasChild && code!=1168)throw new System.ComponentModel.Win32Exception(code);
                                    reconnect=hasChild && existing!=0 && existing!=uint.MaxValue;
                                    id=existing;
                                    if(reconnect && !IsDisconnected(id))throw new Exception("分身正在使用，请从原窗口恢复。");
                                    client.Connect();
                                }catch(Exception ex){MessageBox.Show(form,ex.Message,"桌面分身");}
                            }
                        }
                        int state=client.Connected;
                        form.Text="WWBS 桌面分身 · "+(state==1?"已连接":state==2?
                            (reconnect?"正在重连会话 "+id:"正在连接"):"已断开");
                    };
                    form.FormClosed+=(s,e)=>poll.Dispose();
                    form.FormClosing+=(s,e)=>{if(e.CloseReason==CloseReason.UserClosing && MessageBox.Show("断开连接可能中断后台任务。仍要断开吗？","WWBS",MessageBoxButtons.YesNo)!=DialogResult.Yes)e.Cancel=true;};
                    form.Shown+=(s,e)=>{try{
                            client.Connect();
                            poll.Start();
                        }catch(Exception ex){
                            form.Text="WWBS 桌面分身 · 连接失败";
                            MessageBox.Show("连接失败 0x"+ex.HResult.ToString("X8")+" "+ex.Message);
                            Application.Exit();
                        }
                    };
                    Application.Run(form);
                }
            }
            return 0;
        }catch(Exception ex){if(check)System.IO.File.WriteAllText("build/check.txt",ex.ToString());else MessageBox.Show(ex.Message,"WWBS 桌面分身");return 1;}
    }
}
