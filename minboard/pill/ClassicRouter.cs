// Classic 双层布线器：按实物板框和焊盘重建障碍，使用带拥挤历史的多网协商。
// 每次在单独进程内求解一个工程。网格只用于搜索，最终必须通过嘉立创实铜与 DRC 复核。
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Numerics;
using System.Globalization;

public static partial class ClassicRouter
{
    // 长度单位 mm，0.05 mm 网格适配 0.5 mm 的 MCU 引脚。普通线 0.16，电源 0.25，孔环 0.55。
    const double cell=.05;
    static readonly double[] radius={.080,.125,.275};
    static int NX, NY, N, C;
    static int[] step, prev, mark, done, stampVia;
    static ulong[] avoid, occ;
    static float[] pain, price, cost;
    static sbyte[] initial;
    static double widthMM,heightMM;

    // 上下层使用相同的索引步长；障碍按走线宽度和通孔三类存放，每一位代表一个待布网络。
    static void allocate(double w,double h) {
        widthMM=w; heightMM=h;
        NX=(int)Math.Ceiling(w/cell)+1;
        NY=(int)Math.Ceiling(h/cell)+1;
        N=checked(NX*NY); C=2*N;
        step=new int[]{1,1+NX,NX,NX-1,-1,-NX-1,-NX,1-NX};
        avoid=new ulong[C*3]; occ=new ulong[C*3];
        pain=new float[C*3]; price=new float[C];
        prev=new int[C]; mark=new int[C]; done=new int[C]; stampVia=new int[N];
        cost=new float[C]; initial=new sbyte[C];
    }
    static int tick=0;
    static List<int>[,] dilate=new List<int>[3,3];
    static List<Tree> trees=new List<Tree>();
    static float bend=7,via=76,bottom=1.19f;
    static int rounds=60,seed=1;
    static int X(int a) => a%NX;
    static int Y(int a) => a%N/NX;
    static int L(int a) => a/N;
    static int Id(double x,double y) => (int)Math.Round(x/cell)+(int)Math.Round(y/cell)*NX;
    static float Metric(int a,int b){
        int dx=Math.Abs(X(a)-X(b)),dy=Math.Abs(Y(a)-Y(b));
        return Math.Max(dx,dy)+0.414214f*Math.Min(dx,dy);
    }
    class Terminal
    {
        public List<int> loc=new List<int>();
        public int layer;
        public string name;
        public Terminal(string n){name=n;}
    }
    class Tree
    {
        public string net;
        public ulong bit;
        public int width,index;
        public bool bad=false;
        public float factor;
        public List<Terminal> ends=new List<Terminal>();
        public List<List<int>> paths=new List<List<int>>();
        public List<int> nodes=new List<int>();
        public List<int> paint=new List<int>();
        public Tree(string n,int w,int i,float f){net=n;width=w;index=i;bit=1UL<<i;factor=f;}
    }
    // 静态障碍使用连续线段和真实斜盘，允许同网端接，所有网络禁盘中孔。
    static void obstacle(int k,ulong bit,int mask,double a,double b,double c,double d,double r){
        double phi=r*Math.PI/180, co=Math.Cos(phi), si=Math.Sin(phi);
        double dist=k==0?Math.Sqrt(c*c+d*d)/2:r;
        double x0=k==0?a:Math.Min(a,c),x1=k==0?a:Math.Max(a,c),y0=k==0?b:Math.Min(b,d),y1=k==0?b:Math.Max(b,d);
        double lc=(c-a)*(c-a)+(d-b)*(d-b);
        int mnx=Math.Max(0,(int)Math.Floor((x0-dist-1.45)/cell)),mny=Math.Max(0,(int)Math.Floor((y0-dist-1.45)/cell));
        int mxx=Math.Min(NX-1,(int)Math.Ceiling((x1+dist+1.45)/cell)),mxy=Math.Min(NY-1,(int)Math.Ceiling((y1+dist+1.45)/cell));
        for(int j=mny;j<=mxy;j++)for(int i=mnx;i<=mxx;i++){
            double dx=i*cell-a,dy=j*cell-b,dd;
            if(k==0){
                double u=Math.Max(0,Math.Abs(co*dx+si*dy)-c*.5),v=Math.Max(0,Math.Abs(-si*dx+co*dy)-d*.5);
                dd=Math.Sqrt(u*u+v*v);
            }else{
                double t=lc<1e-10?0:Math.Max(0,Math.Min(1,(dx*(c-a)+dy*(d-b))/lc));
                dx-=t*(c-a);dy-=t*(d-b);
                dd=Math.Sqrt(dx*dx+dy*dy)-r;
            }
            int raw=i+j*NX;
            if(k==5){
                // 机械和丝印的圆头避孔走廊不阻挡同层铜线。
                if(dd<0)avoid[raw+2*C]=ulong.MaxValue;
                continue;
            }
            if(k==6 || k==7){
                // D+/D− 正下方优先留连续地，不在小信号的回流位置随意穿越。
                if(dd<0.64){
                    if(k==6)avoid[raw+2*C]|=ulong.MaxValue;
                    price[raw+N]+=k==6?20f:2f;
                }
                if(dd<0.4 && k==6){avoid[raw+N]|=bit;avoid[raw+N+C]|=bit;}
                continue;
            }
            double gap=k==4?.245:.166;
            for(int z=0;z<2;z++)if((mask&(1<<z))!=0){
                int p=raw+z*N;
                if(dd<radius[0]+gap)avoid[p]|=bit;
                if(dd<radius[1]+gap)avoid[p+C]|=bit;
            }
            if(dd<radius[2]+Math.Max(.17,gap))avoid[raw+2*C]|=bit;
            if((k==0||k==2||k==3||k==4) && dd<radius[2]+.12)avoid[raw+2*C]=ulong.MaxValue;
        }
    }
    static void init(string file){
        for(int i=0;i<3;i++)for(int j=0;j<3;j++){
            var a=dilate[i,j]=new List<int>();
            double span=(radius[i]+radius[j]+.163)/cell;
            for(int u=-16;u<=16;u++)for(int v=-16;v<=16;v++)
                if(u*u+v*v<span*span)a.Add(u+v*NX);
        }
        for(int p=0;p<N;p++){
            double x=X(p)*cell,y=Y(p)*cell;
            double edge=Math.Min(Math.Min(x,y),Math.Min(widthMM-x,heightMM-y));
            for(int k=0;k<3;k++){
                if(edge<.385+radius[k] || Math.Min(x,widthMM-x)+Math.Min(y,heightMM-y)<.4+1.415*(.38+radius[k]))
                    avoid[p+k*C]=avoid[p+k*C+N]=ulong.MaxValue;
            }
        }
        foreach(string row in File.ReadLines(file)){
            if(row.Length==0||row.StartsWith("#"))continue;
            string[] f=row.Split(' ',StringSplitOptions.RemoveEmptyEntries);
            int num=int.Parse(f[1]);
            if(num>=64)throw new InvalidDataException("待布网络超出 64 位表范围");
            if(f[0]=="N")trees.Add(new Tree(f[2],int.Parse(f[3]),num,float.Parse(f[4])));
            else if(f[0]=="T"){
                Terminal t=new Terminal(f[2]);
                for(int i=3;i<f.Length;i+=3){
                    int id=Id(double.Parse(f[i]),double.Parse(f[i+1])),m=int.Parse(f[i+2]);
                    t.layer|=m;
                    for(int z=0;z<2;z++)if((m&(1<<z))>0)t.loc.Add(id+z*N);
                }
                trees[num].ends.Add(t);
            }else if(f[0]=="B"){
                ulong bit=num<0?ulong.MaxValue:~(1UL<<num);
                obstacle(int.Parse(f[2]),bit,int.Parse(f[3]),double.Parse(f[4]),double.Parse(f[5]),double.Parse(f[6]),double.Parse(f[7]),double.Parse(f[8]));
            }
        }
    }
    static void paint(Tree t,int p,int shape){
        // 膨胀半径同时包括两侧铜宽和边缘间距。避免清除别网的重叠标志位。
        for(int k=0;k<3;k++){
            int offset=k*C+(k==2?p%N:p);
            foreach(int shift in dilate[shape,k]){
                int a=offset+shift;
                if(a<0 || a>=occ.Length || (occ[a]&t.bit)!=0)continue;
                occ[a]|=t.bit;t.paint.Add(a);
            }
        }
    }
    static void rip(Tree t){
        foreach(int a in t.paint)occ[a]&=~t.bit;
        t.paths.Clear();t.nodes.Clear();t.paint.Clear();
    }
    // 只在两层交界处打孔，孔环作为两面的真实障碍处理。
    static void install(Tree t){
        foreach(var pth in t.paths){
            int last=-1;
            foreach(int p in pth){
                paint(t,p,t.width);
                if(last>=0 && L(last)!=L(p)){
                    paint(t,last,2);paint(t,p,2);
                }
                last=p;
            }
        }
    }
    // 以已通树的所有可接触节点为起点。每次扩展仅允许 45°，换层只用板内通孔。
    static List<int> connect(Tree t,Terminal target,int goal,float bias,float limit,bool hard){
        int wi=t.width*C;
        int v=++tick;
        var q=new PriorityQueue<int,float>(4096);
        foreach(int p in t.nodes){
            if((avoid[p+wi]&t.bit)!=0 || (hard && occ[p+wi]!=0))continue;
            cost[p]=0;prev[p]=-1;mark[p]=v;initial[p]=-1;
            q.Enqueue(p,Metric(p,goal));
        }
        int match=-1;
        // 斜步代价为根号二，同层转角及换层单独计价。到达某个已相连端子的任意焊盘即可。
        while(q.Count!=0){
            int p=q.Dequeue();
            if(done[p]==v)continue;
            done[p]=v;
            if(target.loc.Contains(p)){match=p;break;}
            int dr=initial[p];
            int z=L(p);
            for(int move=0;move<=8;move++){
                bool hole=move==8;
                if(!hole && dr>=0 && ((move-dr+9)&7)>2)continue;
                int b=hole?(p>=N?p-N:p+N):p+step[move];
                if(done[b]==v)continue;
                int key=hole?2*C+(p%N):b+wi;
                if((avoid[key]&t.bit)!=0 || (avoid[b+wi]&t.bit)!=0)continue;
                if(hole && stampVia[p%N]==t.index+1)continue;
                bool clash=occ[key]!=0;
                if(clash && hard)continue;
                float g;
                if(hole){
                    if(dr<0 && prev[p]>=0)continue;
                    g=via*t.factor+pain[key]*limit+(clash?bias*12:0);
                }else{
                    g=(move%2==1?1.414214f:1.0f)*(z==1?bottom:1.0f);
                    if(dr>=0 && move!=dr)g+=bend;
                    g+=price[b]+pain[key]*limit+(clash?bias:0);
                    if(shadowWeight>0)g+=shadowCost(b);
                }
                g+=cost[p];
                if(mark[b]==v && cost[b]<=g+.0001f)continue;
                cost[b]=g;mark[b]=v;prev[b]=p;initial[b]=(sbyte)(hole?-1:move);
                float h=1.10f*Metric(b,goal)+((target.layer&(1<<L(b)))==0?via*t.factor:0);
                q.Enqueue(b,g+h);
            }
        }
        if(match<0)return null;
        var result=new List<int>();
        for(int p=match;p!=-1;p=prev[p])result.Add(p);
        return result;
    }
    static void blockVia(int p,Tree t){
        int a=p%N;
        for(int y=-13;y<=13;y++)for(int x=-13;x<=13;x++)
            if(x*x+y*y<169 && (uint)(a+y*NX+x)<N)stampVia[a+y*NX+x]=t.index+1;
    }
    static bool route(Tree t,float bias,float limit,bool hard){
        if(t.ends.Count<2)return true;
        List<Terminal> pending=new List<Terminal>(t.ends);
        t.nodes.AddRange(pending[0].loc);pending.RemoveAt(0);
        while(pending.Count>0){
            // 预接子树可能横跨整板，必须考虑全部端点。只对准第一只电容会重复绕回 LDO。
            float best=1e10f;Terminal choose=pending[0];int goal=choose.loc[0];
            foreach(var term in pending){
                foreach(int node in t.nodes)foreach(int dest in term.loc){
                    float trial=Metric(node,dest)+(L(dest)==L(node)?0:20);
                    if(trial<best){best=trial;choose=term;goal=dest;}
                }
            }
            var pth=connect(t,choose,goal,bias,limit,hard);
            if(pth==null){if(!hard)Console.WriteLine("static blocked "+t.net+" near "+choose.name);return false;}
            t.paths.Add(pth);t.nodes.AddRange(pth);t.nodes.AddRange(choose.loc);
            for(int k=1;k<pth.Count;k++)if(L(pth[k])!=L(pth[k-1]))blockVia(pth[k],t);
            pending.Remove(choose);
        }
        return true;
    }
    static void eraseVia(Tree t){
        foreach(var pth in t.paths)for(int k=1;k<pth.Count;k++)
        if(L(pth[k])!=L(pth[k-1])){
            int a=pth[k]%N;
            for(int y=-13;y<=13;y++)for(int x=-13;x<=13;x++)
                if((uint)(a+y*NX+x)<N)stampVia[a+y*NX+x]=0;
        }
    }
    static void summary(Tree t,ref int nv,ref int nb,ref float length){
        foreach(var path in t.paths){
            int last=0;
            for(int j=1;j<path.Count;j++){
                int d=path[j]-path[j-1];
                if(Math.Abs(d)==N){nv++;last=0;continue;}
                if(last!=0 && d!=last)nb++;
                length+=Math.Abs(d)==1||Math.Abs(d)==NX?1f:1.414214f;
                last=d;
            }
        }
    }
    static double score(Tree t){
        int nv=0,nb=0;float l=0;
        summary(t,ref nv,ref nb,ref l);
        return l+nv*via*t.factor+nb*bend;
    }
    // 冲突位置保留代价，提高下一轮从该处重复穿越的成本；不能降低物理边界换取收敛。
    static int mistakes(int loop){
        int count=0;
        ulong bad=0;
        foreach(var t in trees){
            foreach(var path in t.paths){
                int prevNode=-1;
                foreach(int p in path){
                    bool hole=prevNode!=-1 && L(prevNode)!=L(p);
                    int key=hole?2*C+p%N:t.width*C+p;
                    ulong who=occ[key]&~t.bit;
                    if(who!=0){
                        bad|=who|t.bit; count++;
                        pain[key]+=hole?27:1.8f;
                        if(hole)for(int x=-3;x<=3;x++)for(int y=-3;y<=3;y++)
                            if(x*x+y*y<=9)pain[key+x+y*NX]+=2.4f;
                    }
                    prevNode=p;
                }
            }
        }
        foreach(var t in trees)t.bad=(t.bit&bad)!=0;
        return count;
    }
    static void dump(string file){
        using(var w=new StreamWriter(file)){
            foreach(var t in trees)foreach(var path in t.paths){
                w.Write(t.net);
                for(int j=0;j<path.Count;j++){
                    int p=path[j];
                    if(j>0 && j+1<path.Count && p-path[j-1]==path[j+1]-p)continue;
                    w.Write(" "+X(p)+","+Y(p)+","+(L(p)+1));
                }
                w.WriteLine();
            }
        }
    }
    // 先找到无冲突的候选，再以已有导线为硬障碍逐网择优。任何未完成的解都不落盘。
    public static void Solve(string input,string output,double w,double h,int rand,int count,float curve,float hole){
        allocate(w,h);
        CultureInfo.CurrentCulture=CultureInfo.InvariantCulture;
        seed=rand;rounds=count;bend=curve;via=hole;
        init(input);
        var random=new Random(seed);
        int best=int.MaxValue;
        var order=new List<Tree>(trees);
        var timer=System.Diagnostics.Stopwatch.StartNew();
        for(int k=0;k<rounds;k++){
            float bias=1.4f+.55f*k;
            if(k!=0)order=order.OrderBy(z=>random.Next()).ToList();
            foreach(var t in order){
                if(k>0 && !t.bad && k%9!=0)continue;
                rip(t);
                if(!route(t,bias,1,false))return;
                eraseVia(t);install(t);
            }
            int c=mistakes(k);
            int nv=0,nb=0;float length=0;
            foreach(var t in order)summary(t,ref nv,ref nb,ref length);
            if(c==0) { best=0; dump(output); }
            if(k==rounds-1 || c==0)Console.WriteLine($"{k,3}   conflict {c,4}   via {nv}   turns {nb}   {length*cell:F1} mm  {timer.Elapsed.TotalSeconds:F1}s "+(c<75?string.Join(",",order.Where(a=>a.bad).Select(a=>a.net)):""));
            if(c==0)break;
        }
        if(best>0)return;
        // 强制不相交，再按总长度、过孔和折点代价改进；不能为提高评分新增冲突。
        for(int k=0;k<3;k++){
            foreach(var t in order.OrderBy(x=>random.Next())){
                var keep=new List<List<int>>(t.paths);double old=score(t);rip(t);
                bool good=route(t,1,0,true);
                eraseVia(t);
                if(!good||score(t)>=old-.01){t.paths=keep;}
                install(t);
            }
            int nv=0,nb=0;float length=0;
            foreach(var t in order)summary(t,ref nv,ref nb,ref length);
            if(k==2)Console.WriteLine($"pass {k} via {nv} turns {nb} {length*cell:F1}mm");
            if(mistakes(-1)==0)dump(output);
        }
    }
}
