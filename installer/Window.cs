using System;
using System.IO;
using System.Linq;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Diagnostics;
using System.Windows.Forms;
using System.Threading;
using System.Threading.Tasks;
namespace VleoSetup {
 internal sealed class Window:Form {
    readonly Catalog cat;
    readonly Color ink=Color.FromArgb(16,40,56),sub=Color.FromArgb(71,95,110),aqua=Color.FromArgb(0,108,101);
    TextBox source,target;
    Button from,to,main,aux;
    CheckBox consent;
    LinkLabel terms;
    Label hint,detail,stage;
    ProgressBar bar;
    bool busy,done;CancellationTokenSource stop;
    Font F(float n,bool bold){return new Font("Microsoft YaHei UI",n,bold?FontStyle.Bold:FontStyle.Regular,GraphicsUnit.Point);}
    T Add<T>(T x,int left,int top,int width,int height)where T:Control{
       x.SetBounds(left,top,width,height);Controls.Add(x);return x;
    }
    Label TextAt(string text,int x,int y,int w,int h,float size,bool bold,Color color){
       return Add(new Label{Text=text,AutoEllipsis=true,UseMnemonic=false,Font=F(size,bold),ForeColor=color,TextAlign=ContentAlignment.MiddleLeft,BackColor=Color.Transparent},x,y,w,h);
    }
    Button ActionButton(string t,int x,int y,int w,int h,bool primary,EventHandler onClick){
        var b=Add(new Button{Text=t,Font=F(10,true),FlatStyle=FlatStyle.Flat,Cursor=Cursors.Hand,
            BackColor=primary?aqua:Color.FromArgb(235,242,245),ForeColor=primary?Color.White:ink},x,y,w,h);
        b.FlatAppearance.BorderSize=0;b.Click+=onClick;return b;
    }
    TextBox Box(string s,int y){
        return Add(new TextBox{Text=s,Font=F(10,false),ForeColor=ink,BorderStyle=BorderStyle.FixedSingle},34,y,540,31);
    }
    void Choose(TextBox box,bool host){
        using(var picker=new FolderBrowserDialog()){
            picker.Description=host?"选择含有 KSP_x64.exe 的原版游戏目录":"选择存放仿真副本的上级文件夹。将在其下新建 VLEO-13。";
            picker.ShowNewFolderButton=!host;
            if(Directory.Exists(box.Text))picker.SelectedPath=box.Text;
            if(picker.ShowDialog(this)==DialogResult.OK)box.Text=host?picker.SelectedPath:Path.Combine(picker.SelectedPath,"VLEO-13");
        }
    }
    public Window(Catalog c){
        cat=c;
        AutoScaleDimensions=new SizeF(96,96);AutoScaleMode=AutoScaleMode.Dpi;
        Text="VLEO Sim 13  ·  安装器 13.0.1";BackColor=Color.White;
        StartPosition=FormStartPosition.CenterScreen;FormBorderStyle=FormBorderStyle.FixedSingle;
        MaximizeBox=false;ClientSize=new Size(722,540);DoubleBuffered=true;Font=F(10,false);
        var header=Add(new Panel{BackColor=ink},0,0,722,100);
        header.Paint+=(sender,e)=>{
            Graphics g=e.Graphics;g.SmoothingMode=SmoothingMode.AntiAlias;
            float s=header.Width/722f;g.ScaleTransform(s,s);
            using(var pen=new Pen(Color.FromArgb(55,112,126),1.2f))
            using(var bright=new Pen(Color.FromArgb(103,227,199),1.6f))
            using(var dot=new SolidBrush(Color.FromArgb(185,248,193))){
                g.TranslateTransform(602,76);g.RotateTransform(-22);
                g.DrawEllipse(pen,-165,-63,330,126);g.DrawEllipse(bright,-127,-46,254,92);
                g.DrawEllipse(pen,-68,-65,136,136);g.DrawEllipse(pen,-28,-65,56,136);
                g.FillEllipse(dot,-6,-52,12,12);
            }
        };
        var title=TextAt("VLEO Sim 13",31,11,330,48,22,true,Color.White);title.Parent=header;
        var cap=TextAt("超低轨卫星仿真  /  KSP 1.12.5  ·  Windows x64",34,56,408,28,10,false,Color.FromArgb(197,225,227));cap.Parent=header;
        TextAt("原版游戏",32,113,100,28,10,true,ink);
        TextAt("Steam 简体中文版，含 Making History 和 Breaking Ground",134,114,551,28,9,false,sub);
        source=Box(Disk.PickSteam(),148);
        from=ActionButton("选择目录",585,144,103,34,false,delegate{Choose(source,true);});
        TextAt("安装位置",32,188,110,28,10,true,ink);
        TextAt("自动新建独立副本，保留原游戏、模组和存档",134,189,551,28,9,false,sub);
        target=Box(Disk.Destination(),223);
        to=ActionButton("更换位置",585,219,103,34,false,delegate{Choose(target,false);});
        var met=Add(new Panel{BackColor=Color.FromArgb(240,247,248)},34,268,654,46);
        var brief=TextAt("首次下载约 "+Catalog.GiB(c.Traffic)+"      ·      安装后 "+Catalog.GiB(c.Total)+"      ·      建议预留 32 GiB",14,1,627,43,10,true,ink);brief.Parent=met;
        consent=Add(new CheckBox{Text="我已拥有原版及两项 DLC，同意按上游条款用于非商业科研或教学",ForeColor=ink,Font=F(9,false)},34,322,503,30);
        terms=Add(new LinkLabel{Text="来源和使用条件",LinkColor=aqua,ActiveLinkColor=aqua,TextAlign=ContentAlignment.MiddleRight,Font=F(9,false)},544,322,144,30);
        terms.LinkClicked+=delegate{ShowTerms();};
        stage=TextAt(c.Repo==""?"本地验收版  ·  未绑定仓库":"准备安装",32,365,654,24,10,true,ink);
        detail=TextAt(c.Repo==""?"配套文件应与程序放在一起。发布版会自动取回这些文件。":"检查版本后，自动获取模组、仿真引擎、地表影像和教程。",32,391,654,26,9,false,sub);
        bar=Add(new ProgressBar{Maximum=1000,Minimum=0,Style=ProgressBarStyle.Continuous},34,425,654,8);
        hint=TextAt("可中断续装  ·  不需要管理员权限",32,461,350,44,9,false,sub);
        aux=ActionButton("退出",404,463,103,43,false,Aux);
        main=ActionButton("开始安装",518,463,170,43,true,Begin);
        consent.CheckedChanged+=delegate{
            main.Enabled=consent.Checked&&!busy;
            main.BackColor=main.Enabled?aqua:Color.FromArgb(209,225,228);
        };
        main.BackColor=Color.FromArgb(209,225,228);main.Enabled=false;AcceptButton=main;
        Shown+=delegate{ActiveControl=consent;source.Select(0,0);};
        FormClosing+=(sender,e)=>{if(busy){e.Cancel=true;Cancel();}};
    }
    void ShowTerms(){
        using(var diag=new Form{Text="组件来源与使用条件",Size=new Size(685,505),StartPosition=FormStartPosition.CenterParent,Font=F(10,false)}){
            string notes="只在本机复制用户已拥有的 KSP 1.12.5 和两项 DLC，不会从网上下载游戏本体。不会读取原版存档、上传数据或要求账号。联网请求发送给选定的公开下载站点，可能经过其 CDN 和系统代理。\r\n\r\n"+
                "使用前请查看项目说明中的第三方条款。引擎、原版、各模组和模型数据各自适用相应许可。本组合面向非商业科研、教学与学术使用。MSIS 2.1 有专门的学术研究协议，京都大学临时 Dst 数据限非商业使用。确认你符合相关条件后再安装。\r\n"+
                "https://map.nrl.navy.mil/map/pub/nrl/NRLMSIS/NRLMSIS2.1/\r\nhttps://wdc.kugi.kyoto-u.ac.jp/dst_provisional/index.html\r\n\r\n"+
                "使用同一目标目录续装。安装时逐一核对 SHA-256。只有原版与模组匹配的固定版本才会生成。安装完成后请阅读“说明 / 来源和许可.md”和“许可与对应源码”。\r\n\r\n"+
                "配套版本  "+Catalog.Tag+"\r\n"+(cat.Repo==""?"离线准备模式":"https://github.com/"+cat.Repo)+"\r\n\r\n全部下载来源\r\n"+
                String.Join("\r\n\r\n",cat.Parts.Select(p=>p.Name+"\r\n"+String.Join("\r\n",p.Links)+"\r\nSHA-256  "+p.Hash));
            var txt=new RichTextBox{Dock=DockStyle.Fill,Text=notes,ReadOnly=true,DetectUrls=true,BackColor=Color.White,ForeColor=ink,BorderStyle=BorderStyle.None,Font=F(10,false)};
            txt.LinkClicked+=(s,e)=>{if(e.LinkText.StartsWith("https://",StringComparison.OrdinalIgnoreCase))Open(e.LinkText);};
            diag.Padding=new Padding(18);diag.BackColor=Color.White;diag.Controls.Add(txt);diag.ShowDialog(this);
        }
    }
    void Open(string name){
        try{Process.Start(new ProcessStartInfo(name){UseShellExecute=true});}
        catch(Exception e){MessageBox.Show(this,e.Message,"无法打开");}
    }
    void Cancel(){
        if(stop!=null){stop.Cancel();aux.Enabled=false;stage.Text="正在安全停止，请稍候…";}
    }
    void Aux(object sender,EventArgs e){
        if(busy)Cancel();else if(done)Open(Disk.Full(target.Text));else Close();
    }
    async void Begin(object sender,EventArgs e){
        if(busy||!consent.Checked)return;
        if(done){Open(Path.Combine(Disk.Full(target.Text),"启动仿真.cmd"));return;}
        var o=new Options{Source=source.Text,Target=target.Text};
        stop=new CancellationTokenSource();busy=true;
        from.Enabled=to.Enabled=source.Enabled=target.Enabled=consent.Enabled=main.Enabled=false;
        aux.Text="暂停";main.Text="正在安装";bar.Value=0;
        var ui=new Progress<Tuple<double,string,string>>(p=>{
            if(!busy||stop.IsCancellationRequested)return;
            bar.Value=(int)(p.Item1*1000);stage.Text=p.Item2;detail.Text=p.Item3;
            main.Text=p.Item1.ToString("0.0%");hint.Text="安装期间请保留网络连接";
        });
        try{
            await Task.Run(()=>new Installation(cat,o,stop.Token,(p,s,d)=>((IProgress<Tuple<double,string,string>>)ui).Report(Tuple.Create(p,s,d))).Run());
            done=true;bar.Value=1000;stage.Text="安装完成  ·  全部文件已校验";
            detail.Text=Disk.Full(target.Text);main.Text="启动仿真";aux.Text="打开目录";hint.Text="以后双击“启动仿真.cmd”即可";
        }catch(OperationCanceledException){
            stage.Text="已暂停";detail.Text="保留了已校验的内容，下次选择相同位置继续。";
        }catch(Exception ex){
            stage.Text="安装未完成";detail.Text=ex.Message.Replace("\r\n","  ");
            MessageBox.Show(this,ex.Message,"安装未完成",MessageBoxButtons.OK,MessageBoxIcon.Warning);
        }finally{
            busy=false;stop.Dispose();stop=null;
            aux.Enabled=main.Enabled=true;
            if(!done){
                from.Enabled=to.Enabled=source.Enabled=target.Enabled=consent.Enabled=true;
                aux.Text="退出";main.Text="继续安装";hint.Text="保留已校验的内容，可重试";
            }
        }
    }
    public void Preview(string file){
        if(File.Exists(file))throw new IOException("预览文件已存在");
        ShowInTaskbar=false;StartPosition=FormStartPosition.Manual;Location=new Point(-30000,-30000);
        Show();PerformLayout();Application.DoEvents();
        using(var bmp=new Bitmap(Width,Height)){
            DrawToBitmap(bmp,new Rectangle(Point.Empty,Size));
            bmp.Save(file,System.Drawing.Imaging.ImageFormat.Png);Hide();
        }
    }
 }
}
