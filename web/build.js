const fs=require('fs'),d=__dirname,r=f=>fs.readFileSync(d+'/'+f,'utf8');
fs.writeFileSync(d+'/index.html',r('app.src.html').replace('@@ENGINE@@',()=>r('engine.js').trim()).replace('@@APP@@',()=>r('app.js').trim()));
