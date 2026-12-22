using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
class OrangeFrames {
 static Bitmap[] face=new Bitmap[4];
 static void Emit(string action,int i,int f,double angle,double dy,double squash){
   string dir="pet-assets/orange-chibi/frames/"+action;
   Directory.CreateDirectory(dir);
   using(var b=new Bitmap(224,224)){
    using(var g=Graphics.FromImage(b)){
     g.InterpolationMode=InterpolationMode.HighQualityBicubic;
     g.PixelOffsetMode=PixelOffsetMode.HighQuality;
     g.TranslateTransform(112,112+(float)dy);
     g.RotateTransform((float)angle);
     g.ScaleTransform((float)(.30/squash),(float)(.30*squash));
     g.DrawImage(face[f],-315,-315,face[f].Width,face[f].Height);
    }
    b.Save(dir+"/"+i.ToString("00")+".png",ImageFormat.Png);
   }
 }
 static void Main(){
 using(var sheet=new Bitmap("pet-assets/orange-chibi/concept.png")){
  for(int i=0;i<4;i++)face[i]=sheet.Clone(new Rectangle(i%2==0?7:609,(i/2)*627+9, i%2==0?614:627,601),PixelFormat.Format32bppArgb);
 }
 for(int f=1;f<4;f+=2){
  for(int x=0;x<13;x++)for(int y=0;y<601;y++)face[f].SetPixel(x,y,Color.Transparent);
 }
 foreach(string a in new[]{"idle","waving","waiting","running","jumping","failed","review"}){
 int n=a=="idle"?22:8;
 for(int i=0;i<n;i++){
 double t=2*Math.PI*i/n, wave=Math.Sin(t), bounce=Math.Pow(Math.Sin(t/2),2);
 int f=a=="idle"?(i==17?1:0):a=="failed"?(i<2?2:3):a=="waiting"?1:a=="review"?2:a=="jumping"?2:(i>=2&&i<=5?1:0);
 Emit(a,i,f,(a=="failed"?Math.Sin(t*3)*6:wave*(a=="idle"?1.5:11)),a=="jumping"?-20*bounce:a=="waving"?-9*bounce:-1.2*wave,1+.017*wave);
 }}
 for(int i=0;i<64;i++)foreach(int sign in new[]{1,-1})
 Emit(sign>0?"running-right":"running-left",i,i>=16&&i<45?1:0,sign*i*360.0/64,-4*Math.Pow(Math.Sin(i*Math.PI/16),2),1);
 }
}
