// 从一个已布通的网格解起步。先处理按焊盘次序分好的信号组，再处理跨层支路。
// 每轮只临时移除待试的一组导线，所有其余铜边、机械禁区、USB 和去耦通道仍是硬障碍。
// 此处用投影估计另一面被占用的代价。最终取舍由 Python 在专业版原生重铺后重新量铜决定。
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;

public static partial class ClassicRouter
{
    static float shadowWeight = 0;

    // 动态占用已经按线宽和间距膨胀。只看另一面已布的铜，不把禁钻和预留地带当作信号。
    static float shadowCost(int p)
    {
        int other = p < N ? p + N : p - N;
        return occ[other] == 0 ? 0 : shadowWeight;
    }

    // 读取内部的端点/拐点表示，沿直线回填每一个网格点。拒绝跨点换层及越界数据。
    static List<int> expand(string[] fields)
    {
        var result = new List<int>();
        foreach (string value in fields.Skip(1)) {
            int[] xyz = value.Split(',').Select(int.Parse).ToArray();
            if (xyz.Length != 3 || (uint)xyz[0] >= NX || (uint)xyz[1] >= NY || xyz[2]<1 || xyz[2]>2)
                throw new InvalidDataException("路径坐标越界");
            int b = xyz[0] + NX*xyz[1] + N*(xyz[2]-1);
            if (result.Count == 0) { result.Add(b); continue; }
            int a = result[^1];
            int dx = X(b)-X(a), dy = Y(b)-Y(a);
            if (L(a) != L(b)) {
                if (dx != 0 || dy != 0) throw new InvalidDataException("换层点不重合");
                result.Add(b);
                continue;
            }
            if ((dx==0 && dy==0) || (dx!=0 && dy!=0 && Math.Abs(dx)!=Math.Abs(dy)))
                throw new InvalidDataException("路径方向无效");
            int jump = Math.Sign(dx)+NX*Math.Sign(dy);
            for (int p=a; p!=b; ) { p+=jump; result.Add(p); }
        }
        if (result.Count==0) throw new InvalidDataException("空路径");
        return result;
    }

    // 新旧铜均在实际安装后计价，包含组内上下层叠走。孔数与背面长单独计量。
    struct Merit
    {
        public int holes, turns;
        public double length, back, shadows;
        public double cost => length + (bottom-1)*back + shadows + holes*via + turns*bend;
        public void add(Tree t)
        {
            foreach (var path in t.paths) {
                int last = 0;
                for (int k=1; k<path.Count; k++) {
                    int d = path[k]-path[k-1];
                    if (Math.Abs(d)==N) { holes++; last=0; continue; }
                    if (last!=0 && d!=last) turns++;
                    double span = Math.Abs(d)==1 || Math.Abs(d)==NX ? 1.0 : Math.Sqrt(2);
                    length += span;
                    if (L(path[k])==1) back+=span;
                    shadows += shadowCost(path[k]);
                    last=d;
                }
            }
        }
    }

    static Merit evaluate(List<Tree> bundle)
    {
        var value = new Merit();
        foreach (var t in bundle) value.add(t);
        return value;
    }

    // 尝试同组两种进线顺序。通道容不下全组时整组回退，避免某一根抢占后继的唯一出口。
    static void reconsider(List<Tree> bundle, bool tight)
    {
        var keep = bundle.Select(t => new List<List<int>>(t.paths)).ToArray();
        var before = evaluate(bundle);
        foreach (var t in bundle) rip(t);
        bool ok=true;
        foreach (var t in bundle) {
            ok=route(t,1,0,true);
            eraseVia(t);
            if (!ok) break;
            install(t);
        }
        if (ok) {
            var after=evaluate(bundle);
            // 组内可相互让路，整组不得新增孔。最后仍须按全板真实几何复核。
            ok=after.holes<=before.holes && after.cost < before.cost-.01 &&
               after.length<=before.length+(tight ? .01 : Math.Max(4,before.length*.02)) &&
               (!tight || (after.turns<=before.turns && after.back<=before.back+.01 &&
                            after.length<=before.length+.01));
        }
        if (ok) return;
        for (int i=0; i<bundle.Count; i++) {
            var t=bundle[i];
            rip(t);
            t.paths=keep[i];
            install(t);
        }
    }

    // 在不改变端点、分支和换层点的前提下，比较斜段放在两端的八方向最短连接。
    static bool straight(List<int> path, int to, Tree tree)
    {
        int p=path[^1];
        int stepX=Math.Sign(X(to)-X(p)), stepY=Math.Sign(Y(to)-Y(p));
        int jump=stepX+stepY*NX;
        int count=Math.Max(Math.Abs(X(to)-X(p)),Math.Abs(Y(to)-Y(p)));
        for (int j=0; j<count; j++) {
            p+=jump;
            int key=p+tree.width*C;
            if (occ[key]!=0 || (avoid[key]&tree.bit)!=0) return false;
            path.Add(p);
        }
        return p==to;
    }

    // 同时计入新接缝两侧的方向，避免把一个绕行改成盘外的直角或锐角。
    static double spanScore(List<int> path, int a, int b, int lead, int tail)
    {
        int last=lead;
        double value=0;
        for (int i=a+1; i<=b+1; i++) {
            int d=i<=b ? path[i]-path[i-1] : tail;
            if (d==0) break;
            if (last!=0 && d!=last) {
                int diff=Math.Abs(Array.IndexOf(step,d)-Array.IndexOf(step,last));
                if (diff!=1 && diff!=7) return double.PositiveInfinity;
                value+=bend;
            }
            if (i<=b) {
                value+=Math.Abs(d)==1 || Math.Abs(d)==NX ? 1 : Math.Sqrt(2);
                value+=shadowCost(path[i]);
            }
            last=d;
        }
        return value;
    }

    static void shorten(Tree t)
    {
        if (t.paths.Count!=1) return; // 多端树保留所有接入点，由整网协商处理。
        var path=t.paths[0];
        rip(t);
        for (int iteration=0; iteration<10; iteration++) {
            var vertices=new List<int>{0};
            for (int i=1;i+1<path.Count;i++)
                if (path[i]-path[i-1]!=path[i+1]-path[i]) vertices.Add(i);
            vertices.Add(path.Count-1);
            List<int> best=null;
            double saving=.01;
            for (int i=0;i+2<vertices.Count;i++) for (int j=i+2;j<vertices.Count;j++) {
                int a=vertices[i], b=vertices[j];
                if (L(path[vertices[j-1]])!=L(path[b])) break;
                if (L(path[a])!=L(path[vertices[i+1]]) || L(path[a])!=L(path[b])) break;
                int lead=a==0 || L(path[a-1])!=L(path[a]) ? 0 : path[a]-path[a-1];
                int tail=b==path.Count-1 || L(path[b+1])!=L(path[b]) ? 0 : path[b+1]-path[b];
                int dx=X(path[b])-X(path[a]), dy=Y(path[b])-Y(path[a]);
                int diag=(Math.Sign(dx)+NX*Math.Sign(dy))*Math.Min(Math.Abs(dx),Math.Abs(dy));
                double was=spanScore(path,a,b,lead,tail);
                foreach (int mid in new int[]{path[a]+diag,path[b]-diag}) {
                    var section=new List<int>{path[a]};
                    if (!straight(section,mid,t) || !straight(section,path[b],t) || section.Count<2) continue;
                    double now=spanScore(section,0,section.Count-1,lead,tail);
                    if (was-now<=saving || !double.IsFinite(was-now)) continue;
                    var trial=path.Take(a).Concat(section).Concat(path.Skip(b+1)).ToList();
                    if (trial.Distinct().Count()!=trial.Count) continue;
                    best=trial;
                    saving=was-now;
                }
            }
            if (best==null) break;
            path=best;
        }
        t.paths.Add(path);
        install(t);
    }

    // 复位、模式选择等多端网络按最近端子生长时，先连接的长线可能围住尚未接入的引脚。
    // 轮换真实接入端作为起点，比较整棵树。无需推断网名或写死各块板的引出坐标。
    static void changeRoot(Tree t, bool tight)
    {
        if (t.ends.Count < 3 || t.ends.Count > 6) return;
        var original = t.ends;
        for (int i=1; i<original.Count; i++) {
            t.ends=original.Skip(i).Concat(original.Take(i)).ToList();
            reconsider(new List<Tree>{t},tight);
        }
        t.ends=original;
    }

    public static void Improve(string input,string original,string output,double w,double h,int effort)
    {
        CultureInfo.CurrentCulture=CultureInfo.InvariantCulture;
        allocate(w,h);
        init(input);
        var byName=trees.ToDictionary(t=>t.net);
        var bundles=new List<List<Tree>>();
        foreach (string row in File.ReadLines(original)) {
            string[] fields=row.Split(' ',StringSplitOptions.RemoveEmptyEntries);
            if (fields.Length==0) continue;
            if (fields[0]=="@") bundles.Add(fields.Skip(1).Select(n=>byName[n]).ToList());
            else byName[fields[0]].paths.Add(expand(fields));
        }
        foreach (var t in trees) {
            if (t.paths.Count!=t.ends.Count-1) throw new InvalidDataException("未给出完整的起始路径");
            install(t);
        }
        if (mistakes(-1)!=0) throw new InvalidDataException("输入路径已冲突");
        bool tight=effort==1;
        bend=tight?10:14; via=tight?105:142; bottom=tight?1.52f:2.1f;
        shadowWeight=tight?.28f:.56f;
        if (effort!=0) {
            foreach (var t in trees) changeRoot(t,tight);
            for (int pass=0;pass<2;pass++) {
                foreach (var group in bundles) {
                    reconsider(group,tight);
                    group.Reverse();
                }
                // 先给背面占线多的支路尝试回正面，再用腾出的空间理顺其他信号。
                var order=trees.OrderByDescending(t=>t.paths.Sum(p=>p.Count(n=>L(n)==1))).ToArray();
                foreach (var t in order) reconsider(new List<Tree>{t},tight);
            }
            foreach (var t in trees) changeRoot(t,tight);
        }
        foreach (var t in trees) shorten(t);
        if (mistakes(-1)==0) dump(output);
    }
}
