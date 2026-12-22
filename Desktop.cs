using System.IO;
using System.Diagnostics;
using System.ComponentModel;
﻿using System;
using System.Drawing;
using System.Threading;
using System.Windows.Forms;
using System.Runtime.InteropServices;
[ComImport, Guid("302D8188-0052-4807-806A-362B628F9AC5"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface Extended {
    void Put([MarshalAs(UnmanagedType.BStr)] string name,[In, MarshalAs(UnmanagedType.Struct)] ref object value);
}
partial class Desktop : AxHost {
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
    [DllImport("kernel32.dll")] static extern ulong GetTickCount64();
    [STAThread] static int Main(string[] args){
        bool check=args.Length>0 && args[0]=="--check";
        try{
            if(args.Length==1 && args[0]=="--boot"){
                if(File.Exists(History) && File.GetLastWriteTimeUtc(History)<DateTime.UtcNow.AddMilliseconds(-(double)GetTickCount64()).AddSeconds(-2))
                    Snapshot("重启后首次打开 WWBS");
                return 0;
            }
            if(args.Length==1 && args[0]=="--diagnose"){Snapshot("手动诊断");return 0;}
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
                    var options=new Button{Text="分身设置",AutoSize=true,FlatStyle=FlatStyle.Flat,BackColor=theme[2],ForeColor=theme[4]};
                    options.FlatAppearance.BorderColor=theme[3];
                    bar.Controls.Add(options);
                    options.Click+=(s,e)=>menu.Show(options,0,options.Height);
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
                    Action<Action> safe=work=>{try{work();}catch(Exception ex){MessageBox.Show(form,ex.Message,"WWBS 分身");}};
                    menu.Items.Add("保存或更新自动登录凭据…",null,(s,e)=>safe(()=>SaveLogin(form)));
                    menu.Items.Add("清除 WWBS 分身凭据",null,(s,e)=>safe(()=>{
                        Forget();MessageBox.Show(form,"已清除，下次打开时使用系统登录。");
                    }));
                    menu.Items.Add("查看环境诊断记录",null,(s,e)=>safe(()=>{
                        if(!File.Exists(History)){MessageBox.Show(form,"诊断尚未完成。");return;}
                        Process.Start(Path.Combine(Environment.SystemDirectory,"notepad.exe"),"\""+History+"\"");
                    }));
                    var auto=new ToolStripMenuItem("注销后关闭系统子会话功能"){Checked=File.Exists(AutoFile)};
                    menu.Items.Add(auto);
                    auto.Click+=(s,e)=>safe(()=>{
                        if(auto.Checked)File.Delete(AutoFile);
                        else{
                            if(MessageBox.Show(form,"此设置也会影响 BetterGI 等分身工具。确认启用？","WWBS",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)return;
                            Directory.CreateDirectory(Home);File.WriteAllText(AutoFile,"1");
                        }
                        auto.Checked=File.Exists(AutoFile);
                    });
                    menu.Items.Add("注销分身并退出",null,(s,e)=>{show();form.Close();});
                    long supplied=0;
                    Action<int> failure=code=>{
                        if(supplied==0 || (code!=0 && code!=-1073741715 && code!=unchecked((int)0xc000006a)))return;
                        long old=supplied;supplied=0;
                        safe(()=>Reject(old));
                    };
                    ComEventsHelper.Combine((object)client,new Guid("336d5562-efa8-482e-8cb3-c5c0fc7a7db6"),22,failure);
                    if(check){
                        if((int)keyboard.KeyboardHookMode!=1)return 3;
                        if(tray.Text!="WWBS 桌面分身" || menu.Items.Count!=7)return 2;
                        if(!Allowed(5,5,1,1)||Allowed(1,1,1,2)||Allowed(5,6,1,2)||Allowed(2,2,1,2)||Allowed(0,0,1,2)||Allowed(uint.MaxValue,uint.MaxValue,1,2))return 4;
                        return 0;
                    }
                    bool reconnect=found && id!=uint.MaxValue && id!=0;
                    bool ending=false,finished=false;
                    DateTime limit=DateTime.MinValue;
                    if(reconnect){
                        VerifyChild(id);
                        if(!IsDisconnected(id))throw new Exception("分身正在使用或登录中，请从原窗口恢复，避免中断任务。");
                        var answer=MessageBox.Show("发现已断开的分身 "+id+"。选择“是”恢复，选择“否”进入注销确认，取消则退出。","WWBS",MessageBoxButtons.YesNoCancel);
                        if(answer==DialogResult.Cancel)return 0;
                        if(answer==DialogResult.No){
                            if(MessageBox.Show("注销分身 "+id+" 将结束其中所有程序，未保存内容会丢失。是否继续？","WWBS",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)return 0;
                            EndChild(id,true);ending=true;limit=DateTime.UtcNow.AddSeconds(30);
                        }
                    }
                    if(!ending){
                        Snapshot("连接前");
                        if(reconnect){VerifyChild(id);if(!IsDisconnected(id))throw new Exception("分身正在使用。");}
                    }
                    if(!enabled){
                        if(MessageBox.Show("是否启用 Windows 本机子会话功能？该设置会保留。","WWBS",MessageBoxButtons.YesNo)!=DialogResult.Yes)return 0;
                        if(!WTSEnableChildSessions(true))throw new System.ComponentModel.Win32Exception();
                    }
                    var poll=new System.Windows.Forms.Timer{Interval=300};
                    poll.Tick+=(s,e)=>{
                        if(ending){
                            try{
                                if(Gone()){
                                    finished=true;poll.Stop();
                                    if(auto.Checked && Gone() && !WTSEnableChildSessions(false))
                                        MessageBox.Show("已注销，关闭系统子会话功能失败："+new Win32Exception().Message);
                                    Snapshot("注销后");form.Close();return;
                                }
                                if(DateTime.UtcNow>limit)throw new Exception("尚未确认注销完成。未关闭系统子会话功能。");
                            }catch(Exception ex){finished=true;poll.Stop();MessageBox.Show(ex.Message);form.Close();}
                            return;
                        }
                        if(restore.WaitOne(0)){
                            show();
                            if(client.Connected==0){
                                poll.Stop();
                                try{
                                    if(Gone()){reconnect=false;client.Connect();}
                                    else if(reconnect && IsDisconnected(id)){
                                        VerifyChild(id);
                                        if(MessageBox.Show(form,"恢复已断开的分身 "+id+"？","WWBS",MessageBoxButtons.YesNo)==DialogResult.Yes)
                                            client.Connect();
                                    }else MessageBox.Show(form,"会话状态已变化，请关闭本窗口后重新打开分身。");
                                }catch(Exception ex){MessageBox.Show(form,ex.Message);}
                                finally{poll.Start();}
                            }
                        }
                        int state=client.Connected;
                        if(state==1 && !reconnect){
                            uint candidate;
                            if(WTSGetChildSessionId(out candidate) && candidate!=0 && candidate!=uint.MaxValue){
                                id=candidate;reconnect=true;
                            }
                        }
                        form.Text="WWBS 桌面分身 · "+(state==1?"已连接":state==2?
                            (reconnect?"正在重连会话 "+id:"正在连接"):"已断开");
                    };
                    form.FormClosed+=(s,e)=>poll.Dispose();
                    form.FormClosing+=(s,e)=>{
                        if(finished || e.CloseReason!=CloseReason.UserClosing)return;
                        if(ending){e.Cancel=true;return;}
                        try{
                            if(Gone())return;
                            if(!reconnect){
                                MessageBox.Show(form,"连接尚未确认，已保留现有会话。请重新打开分身检查。");
                                return;
                            }
                            VerifyChild(id);
                            e.Cancel=true;
                            if(MessageBox.Show(form,"注销分身 "+id+" 将结束其中的游戏和所有程序，未保存内容会丢失。确认注销？如需继续运行，请取消并隐藏到托盘。","WWBS",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)return;
                            EndChild(id,false);
                            ending=true;limit=DateTime.UtcNow.AddSeconds(30);
                            form.Text="WWBS · 正在等待注销完成";
                        }catch(Exception ex){MessageBox.Show(form,ex.Message+" 未执行进一步操作。","WWBS");e.Cancel=false;}
                    };
                    form.Shown+=(s,e)=>{try{
                            if(!ending){
                                supplied=Supply((object)client);
                                client.Connect();
                            }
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
