/* Ofek engine: balances, 600 simulated futures for 92 days, purchase timing. Pure functions, no DOM. */
const E=(()=>{
const N=600,T=92,CONF=.85;
const pad=n=>String(n).padStart(2,'0'),parts=s=>s.split('-').map(Number);
const iso=(y,m,d)=>{const t=new Date(Date.UTC(y,m-1,d));return t.getUTCFullYear()+'-'+pad(t.getUTCMonth()+1)+'-'+pad(t.getUTCDate())};
const addD=(s,n)=>{const[y,m,d]=parts(s);return iso(y,m,d+n)},ym=s=>s.slice(0,7),addM=(k,n)=>{const[y,m]=parts(k);return ym(iso(y,m+n,1))};
const dim=k=>{const[y,m]=parts(k);return new Date(Date.UTC(y,m,0)).getUTCDate()},onDay=(k,d)=>k+'-'+pad(Math.min(d,dim(k)));
const diff=(a,b)=>{const u=s=>{const[y,m,d]=parts(s);return Date.UTC(y,m-1,d)};return Math.round((u(b)-u(a))/864e5)};
const wd=s=>{const[y,m,d]=parts(s);return new Date(Date.UTC(y,m-1,d)).getUTCDay()};
const rng=s=>()=>{s|=0;s=s+0x6D2B79F5|0;let t=Math.imul(s^s>>>15,1|s);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296};
// bought before the charge day: charged this month, otherwise next month
const chargeOf=(s,c)=>s<onDay(ym(s),c)?onDay(ym(s),c):onDay(addM(ym(s),1),c);
const out=t=>t.type==='expense'||t.type==='tithe';

function balances(tx,cfg,today){
  const A={bank:0,cash:0},pend={},ev=[];let owed=0;
  for(const t of tx){if(t.date>today)continue;
    if(t.type==='income'&&t.rate)owed+=t.amount*t.rate/100;if(t.type==='tithe')owed-=t.amount;
    if(out(t)&&t.pay==='card'&&cfg.card){const c=chargeOf(t.date,cfg.card);c>today?pend[c]=(pend[c]||0)+t.amount:ev.push([c,0,0,'bank',-t.amount])}
    else if(out(t))ev.push([t.date,1,t.at,t.pay==='cash'?'cash':'bank',-t.amount]);
    else if(t.type==='income')ev.push([t.date,1,t.at,t.pay==='cash'?'cash':'bank',t.amount]);
    else if(t.type==='move')ev.push([t.date,1,t.at,t.from,-t.amount],[t.date,1,t.at,t.to,t.amount]);
    else if(t.type==='count')ev.push([t.date,1,t.at,t.acc,t.amount,1]);
  }
  ev.sort((a,b)=>a[0]<b[0]?-1:a[0]>b[0]?1:a[1]-b[1]||a[2]-b[2]);
  for(const e of ev)A[e[3]]=e[5]?e[4]:A[e[3]]+e[4];
  owed=Math.max(0,owed);const card=Object.values(pend).reduce((a,b)=>a+b,0);
  return{...A,pend,card,owed,liquid:A.bank+A.cash-owed,free:A.bank+A.cash-owed-card};
}
// how this person really spends, day by day; the setup figure is used until three weeks are logged
function habits(tx,cfg,today){
  const names=new Set(cfg.bills.map(b=>b.n)),rows=tx.filter(t=>t.type==='expense'&&!t.once&&!names.has(t.cat)&&t.date<=today);
  const first=rows.reduce((a,t)=>t.date<a?t.date:a,today),n=Math.min(60,diff(first,today)+1),from=addD(today,1-n);
  if(n<21||rows.length<12)return{learned:false,days:n,mean:cfg.spend/30.4,share:cfg.card?.65:0};
  const day=Array(n).fill(0),dow=Array(n);let all=0,card=0;
  for(let i=0;i<n;i++)dow[i]=wd(addD(from,i));
  for(const t of rows)if(t.date>=from){day[diff(from,t.date)]+=t.amount;all+=t.amount;if(t.pay==='card')card+=t.amount}
  const pools=[[],[]];day.forEach((v,i)=>pools[dow[i]===4||dow[i]===5?1:0].push(v));
  return{learned:true,days:n,mean:all/n,share:all?card/all:0,pools};
}
/* opt: extra=[{day,amount}] one-time purchases (positive = money out), work = days added per month, spend = factor on daily spending */
function simulate(tx,cfg,today,opt={}){
  const B=balances(tx,cfg,today),H=habits(tx,cfg,today),r=rng(20270101),net=1-(cfg.tithe||0)/100,inc=cfg.inc,cur=ym(today),f=opt.spend??1;
  const dates=Array.from({length:T},(_,i)=>addD(today,i)),idx=Object.fromEntries(dates.map((d,i)=>[d,i])),wk=dates.map(d=>wd(d)===4||wd(d)===5),ci=dates.map(d=>cfg.card?idx[chargeOf(d,cfg.card)]??T:0);
  const paid=(k,name)=>tx.some(t=>t.type==='expense'&&t.cat===name&&ym(t.date)===k),got=k=>onDay(k,inc.day)<=(cfg.start||'')||tx.some(t=>t.type==='income'&&t.cat==='משכורת'&&ym(t.date)===k);
  const worked=k=>tx.filter(t=>t.type==='work'&&ym(t.date)===k).length,months=[0,1,2,3,4].map(i=>addM(cur,i-1));
  const fixed=new Float64Array(T),events=[],pays=[];
  for(const[c,a]of Object.entries(B.pend)){if(idx[c]!=null)fixed[idx[c]]-=a}
  for(const k of months.slice(1)){
    for(const b of cfg.bills){let d=onDay(k,b.day);if(paid(k,b.n))continue;if(d<today&&k===cur)continue;if(d<=today)d=addD(today,1);
      if(b.pay==='card'&&cfg.card){const i=ci[idx[d]??-1];if(i<T)fixed[i]-=b.a}else if(idx[d]!=null)fixed[idx[d]]-=b.a;
      if(idx[d]!=null)events.push({date:d,n:b.n,a:-b.a})}
    let p=onDay(k,inc.day);if(got(k))continue;if(p<=today)p=diff(p,today)<=5?addD(today,1):null;if(p&&idx[p]!=null)pays.push({k,i:idx[p],w:worked(addM(k,-1)),past:addM(k,-1)<cur});
  }
  for(const x of opt.extra||[]){const d=Math.max(0,Math.min(T-1,x.day||0)),i=x.amount>0?ci[d]:d;if(i<T)fixed[i]-=x.amount}
  const paths=Array.from({length:T},()=>new Float64Array(N)),suf=Array.from({length:T},()=>new Float64Array(N)),fm=1.35,low=.86;
  const gauss=()=>Math.sqrt(-2*Math.log(1-r()))*Math.cos(6.2831853*r()),mix=(m,s)=>m*s*Math.exp(.8*gauss()-.32),again=P=>P.map(()=>P[Math.floor(r()*P.length)]);
  let ok=0;const payAvg=pays.map(()=>0);
  for(let n=0;n<N;n++){
    // each future gets its own resampled history: the days we saw may not be typical
    const add=new Float64Array(T),own=H.learned?H.pools.map(again):H.mean*Math.exp(.2*gauss()-.02);
    pays.forEach((p,j)=>{let a=inc.a;if(inc.type==='day'){const lo=inc.lo+(opt.work||0),hi=inc.hi+(opt.work||0),d=Math.max(0,(lo+hi)/2+gauss()*(hi-lo)/2.56);a=inc.a*Math.round(p.past?p.w||d:Math.max(p.w,d))}a*=net;add[p.i]+=a;payAvg[j]+=a/N});
    for(let i=1;i<T;i++){const we=wk[i];let s;
      if(H.learned){const P=own[we?1:0].length?own[we?1:0]:own[0];s=P[Math.floor(r()*P.length)]}else s=mix(own,we?fm:low);
      s*=f;const c=s*H.share;add[i]-=s-c;if(ci[i]<T)add[ci[i]]-=c}
    let v=B.liquid;for(let i=0;i<T;i++){v+=add[i]+fixed[i];paths[i][n]=v}
    let m=Infinity;for(let i=T-1;i>=0;i--){m=Math.min(m,paths[i][n]);suf[i][n]=m}
    if(suf[0][n]>=0)ok++;
  }
  pays.forEach((p,j)=>events.push({date:dates[p.i],n:'משכורת',a:payAvg[j],est:inc.type==='day'}));
  const q=(a,p)=>a[Math.min(N-1,Math.floor(p*N))],band=paths.map(a=>{const s=Float64Array.from(a).sort();return[q(s,.1),q(s,.5),q(s,.9)]});
  suf.forEach(a=>a.sort());
  if(cfg.card){let shown=0;for(let i=1;i<T&&shown<3;i++)if(dates[i]===onDay(ym(dates[i]),cfg.card)){shown++;let est=B.pend[dates[i]]||0;for(let j=1;j<i;j++)if(ci[j]===i)est+=H.mean*f*H.share;for(const b of cfg.bills)if(b.pay==='card')est+=b.a;events.push({date:dates[i],n:'חיוב אשראי',a:-est,est:true})}}
  events.sort((a,b)=>a.date<b.date?-1:a.date>b.date?1:b.a-a.a);
  const room=i=>ci[i]>=T||q(suf[i],1-CONF)<0?0:Math.max(0,q(suf[ci[i]],1-CONF)),roomKeeping=(i,keep)=>q(suf[i],1-CONF)<keep?0:Math.max(0,room(i)-keep),lowI=band.reduce((a,b,i)=>b[1]<band[a][1]?i:a,0);
  const earliest=(x,keep=0)=>{for(let i=0;i<T-14;i++)if(ci[i]<T-7&&roomKeeping(i,keep)>=x)return i;return-1};
  return{B,H,covers:i=>ci[i]<T,roomAt:(i,keep=0)=>i<T-14?roomKeeping(i,keep):0,leftAfter:(i,x)=>Math.max(0,Math.min(q(suf[i],1-CONF),room(i)-x)),dates,band,ok:ok/N,events,lowI,room:Math.floor(room(0)/10)*10,earliest,CONF};
}
return{simulate,balances,habits,chargeOf,addD,addM,ym,diff,wd,dim,onDay,parts,T,N};
})();
