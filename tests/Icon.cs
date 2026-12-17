using System;
using System.IO;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
class IconGenerator {
    [STAThread] static void Main(){
        var pic=new DrawingVisual();
        using(var dc=pic.RenderOpen()){
            dc.DrawRoundedRectangle(new SolidColorBrush(Color.FromRgb(19,20,25)),null,new Rect(0,0,96,96),22,22);
            dc.DrawGeometry(new SolidColorBrush(Color.FromRgb(255,130,89)),null,
                Geometry.Parse("M12,23 L30,23 46,57 64,17 84,17 54,79 38,79 Z"));
            dc.DrawGeometry(new SolidColorBrush(Color.FromRgb(255,190,153)),null,
                Geometry.Parse("M38,23 L52,23 45,39 Z"));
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
