using System;
using System.IO;
using System.Text;
using System.Diagnostics;
using System.Diagnostics.Eventing.Reader;
using System.Runtime.InteropServices;
using System.Windows.Forms;
using System.ComponentModel;

partial class Desktop {
    [DllImport("wtsapi32.dll",SetLastError=true)]
    static extern bool WTSLogoffSession(IntPtr server,uint sid,bool wait);
    [DllImport("kernel32.dll")] static extern uint WTSGetActiveConsoleSessionId();
    static bool Allowed(uint target,uint child,uint self,uint console){
        return target!=0 && target!=uint.MaxValue && child==target && target!=self && target!=console;
    }
    static void VerifyChild(uint target){
        uint actual;
        if(!WTSGetChildSessionId(out actual) ||
           !Allowed(target,actual,(uint)Process.GetCurrentProcess().SessionId,WTSGetActiveConsoleSessionId()))
            throw new Exception("子会话身份已变化或无法核实，已取消注销。");
    }
    static bool Gone(){
        uint current;
        if(WTSGetChildSessionId(out current))return false;
        int error=Marshal.GetLastWin32Error();
        if(error!=1168)throw new Win32Exception(error);
        return true;
    }
    static void EndChild(uint target,bool stale){
        if(stale && !IsDisconnected(target))throw new Exception("分身已重新连接，已取消注销。");
        VerifyChild(target);
        if(!WTSLogoffSession(IntPtr.Zero,target,false))throw new Win32Exception();
    }
    static readonly string Home=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"WWBS");
    static readonly string History=Path.Combine(Home,"desktop-health.txt");
    static readonly string AutoFile=Path.Combine(Home,"disable-after-logoff.flag");
    static void Snapshot(string stage){
        try{
            var report=new StringBuilder(DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss")+" "+stage);
            uint child; bool enabled;
            report.Append("  子会话功能="+(WTSIsChildSessionsEnabled(out enabled)?enabled.ToString():"未知"));
            report.Append("  会话="+(WTSGetChildSessionId(out child)?child.ToString():"未检测到"));
            report.Append("  RDP组件="+File.Exists(Path.Combine(Environment.SystemDirectory,"mstscax.dll")));
            report.Append("  Hello登录策略="+Microsoft.Win32.Registry.GetValue(
                @"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Windows NT\CurrentVersion\PasswordLess\Device","DevicePasswordLessBuildVersion","未配置"));
            string ngc="未知";
            try{
                using(var p=Process.Start(new ProcessStartInfo(Path.Combine(Environment.SystemDirectory,"dsregcmd.exe"),"/status"){
                    UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true})){
                    var output=p.StandardOutput.ReadToEndAsync();
                    if(p.WaitForExit(5000) && output.Wait(500)){
                        var match=System.Text.RegularExpressions.Regex.Match(output.Result,@"(?im)^\s*NgcSet\s*:\s*(YES|NO)");
                        if(match.Success)ngc=match.Groups[1].Value;
                    }else if(!p.HasExited)p.Kill();
                }
            }catch{}
            report.Append("  Hello密钥已配置="+ngc);
            foreach(string log in new[]{"HelloForBusiness","Biometrics","TerminalServices-LocalSessionManager"}){
                report.Append("\r\n  "+log+" 近24小时警告/错误 ");
                try{
                    var query=new EventLogQuery("Microsoft-Windows-"+log+"/Operational",PathType.LogName,
                        "*[System[(Level=1 or Level=2 or Level=3) and TimeCreated[timediff(@SystemTime)<=86400000]]]"){ReverseDirection=true};
                    using(var reader=new EventLogReader(query)){
                        for(int i=0;i<4;i++)using(var ev=reader.ReadEvent()){
                            if(ev==null){if(i==0)report.Append("无");break;}
                            report.AppendFormat("{0:MM-dd HH:mm} #{1} ",ev.TimeCreated,ev.Id);
                        }
                    }
                }catch{report.Append("不可读");}
            }
            Directory.CreateDirectory(Home);
            if(File.Exists(History) && new FileInfo(History).Length>131072)File.WriteAllText(History,"");
            File.AppendAllText(History,report.ToString()+"\r\n",Encoding.UTF8);
        }catch{}
    }
    const string Target="WWBS/Desktop/localhost";
    [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)]
    struct Cred{
        public uint flags,type; public string target,comment; public long written;
        public uint size;public IntPtr blob;public uint persist,count;public IntPtr attributes;
        public string alias,user;
    }
    [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)]
    struct Prompt{public int size;public IntPtr owner;public string message,title;public IntPtr banner;}
    [DllImport("credui.dll",CharSet=CharSet.Unicode)] static extern int CredUIPromptForCredentialsW(
        ref Prompt ui,string target,IntPtr reserved,int error,StringBuilder username,int length,IntPtr password,int limit,ref bool save,int flags);
    [DllImport("advapi32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool CredWriteW(ref Cred c,uint flags);
    [DllImport("advapi32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool CredReadW(string name,uint type,uint flags,out IntPtr ptr);
    [DllImport("advapi32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool CredDeleteW(string name,uint type,uint flags);
    [DllImport("advapi32.dll")] static extern void CredFree(IntPtr ptr);
    static void Forget(){
        if(!CredDeleteW(Target,1,0) && Marshal.GetLastWin32Error()!=1168)throw new Win32Exception();
    }
    static void SaveLogin(Form form){
        var ui=new Prompt{size=Marshal.SizeOf(typeof(Prompt)),owner=form.Handle,title="WWBS 分身自动登录",
            message="确认后将账户和密码保存至本机 Windows 凭据管理器，下次连接时使用。请输入 Windows 密码，勿填 PIN。"};
        var user=new StringBuilder(514);
        IntPtr buffer=Marshal.AllocCoTaskMem(1024);
        bool save=false;
        try{
            Marshal.WriteInt16(buffer,0);
            int code=CredUIPromptForCredentialsW(ref ui,Target,IntPtr.Zero,0,user,user.Capacity,buffer,512,ref save,0x40000|0x80|2);
            if(code==1223)return;
            if(code!=0)throw new Win32Exception(code);
            int bytes=0;
            while(bytes<1024 && Marshal.ReadInt16(buffer,bytes)!=0)bytes+=2;
            if(bytes==0 || bytes>=1024 || user.Length==0)throw new Exception("请填写账户和密码。");
            var c=new Cred{target=Target,type=1,persist=2,user=user.ToString(),blob=buffer,size=(uint)bytes};
            if(!CredWriteW(ref c,0))throw new Win32Exception();
            MessageBox.Show(form,"已保存，下次打开分身时生效。","WWBS");
        }finally{
            for(int i=0;i<1024;i+=2)Marshal.WriteInt16(buffer,i,0);
            Marshal.FreeCoTaskMem(buffer);
        }
    }
    static long Supply(dynamic client){
        IntPtr ptr;
        if(!CredReadW(Target,1,0,out ptr))return 0;
        try{
            var c=(Cred)Marshal.PtrToStructure(ptr,typeof(Cred));
            if(c.size==0 || c.size>1024 || c.size%2!=0)return 0;
            client.UserName=c.user;
            client.AdvancedSettings2.ClearTextPassword=Marshal.PtrToStringUni(c.blob,(int)c.size/2);
            return c.written;
        }finally{CredFree(ptr);}
    }
    static void Reject(long stamp){
        IntPtr ptr;
        if(stamp==0 || !CredReadW(Target,1,0,out ptr))return;
        try{if(((Cred)Marshal.PtrToStructure(ptr,typeof(Cred))).written==stamp)Forget();}
        finally{CredFree(ptr);}
    }
}

