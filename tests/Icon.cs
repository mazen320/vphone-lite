using System;
using System.IO;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
class IconGenerator {
    [STAThread] static void Main(){
        var pic=new DrawingVisual();
        using(var dc=pic.RenderOpen()){
            dc.DrawRoundedRectangle(new SolidColorBrush(Color.FromRgb(8,50,46)),null,new Rect(0,0,96,96),22,22);
            var pen=new Pen(new SolidColorBrush(Color.FromRgb(140,242,192)),10);
            pen.StartLineCap=pen.EndLineCap=PenLineCap.Round;
            pen.LineJoin=PenLineJoin.Round;
            dc.DrawGeometry(null,pen,Geometry.Parse("M18,26 L41,72 L53,72 L78,20 M40,25 L48,41 L57,23"));
        }
        var bmp=new RenderTargetBitmap(96,96,96,96,PixelFormats.Pbgra32);bmp.Render(pic);
        var png=new PngBitmapEncoder();png.Frames.Add(BitmapFrame.Create(bmp));
        using(var ms=new MemoryStream())using(var wr=new BinaryWriter(File.Create(".build/Lite.ico"))){
            png.Save(ms);
            wr.Write(new byte[]{0,0,1,0,1,0,96,96,0,0,1,0,32,0});
            wr.Write((int)ms.Length);wr.Write(22);wr.Write(ms.ToArray());
        }
    }
}
