"use strict";
const colors = { accent:"#655bd9", light:"#9b93ee", grid:"#e8ebf2", ink:"#738099" };
function fmt(n,type){
  if(type==="percent")return (n*100).toFixed(n===0?0:1)+"%";
  if(type==="money")return "£"+new Intl.NumberFormat("en-GB",{notation:Math.abs(n)>=1000?"compact":"standard",maximumFractionDigits:1}).format(n);
  return new Intl.NumberFormat("en-GB",{notation:Math.abs(n)>=1000?"compact":"standard",maximumFractionDigits:1}).format(n);
}
function full(n,type){
  if(type==="percent")return (n*100).toFixed(1)+"%";
  if(type==="money")return new Intl.NumberFormat("en-GB",{style:"currency",currency:"GBP"}).format(n);
  return new Intl.NumberFormat("en-GB",{maximumFractionDigits:2}).format(n);
}
function draw(canvas){
  if(canvas.offsetWidth===0)return;
  const records=JSON.parse(canvas.dataset.chart||"[]"), value=canvas.dataset.value, label=canvas.dataset.label, kind=canvas.dataset.kind, format=canvas.dataset.format;
  const rows=records.filter(r=>Number.isFinite(Number(r[value]))&&r[value]!==null);
  const width=canvas.clientWidth,height=canvas.clientHeight,ratio=Math.min(window.devicePixelRatio||1,2);
  canvas.width=Math.round(width*ratio);canvas.height=Math.round(height*ratio);
  const ctx=canvas.getContext("2d");ctx.scale(ratio,ratio);ctx.clearRect(0,0,width,height);
  ctx.font="11px system-ui, sans-serif";ctx.fillStyle=colors.ink;
  if(!rows.length){ctx.textAlign="center";ctx.fillText("No data available for this selection",width/2,height/2);canvas._points=[];return;}
  const pad={left:58,right:16,top:15,bottom:kind==="scatter"?38:48};
  const w=width-pad.left-pad.right,h=height-pad.top-pad.bottom;
  if(w<20||h<20)return;
  const max=Math.max(...rows.map(r=>Number(r[value])),1e-10);
  const stepBase=Math.pow(10,Math.floor(Math.log10(max/4)));
  const step=Math.ceil(max/4/stepBase)*stepBase;
  const upper=kind==="scatter"?step*4:format==="percent"?Math.max(1,step*4):step*4;
  const y=n=>pad.top+h-(n/upper)*h;
  ctx.strokeStyle=colors.grid;ctx.lineWidth=1;ctx.textAlign="right";
  for(let i=0;i<=4;i++){const n=upper*i/4,py=y(n);ctx.beginPath();ctx.moveTo(pad.left,py);ctx.lineTo(width-pad.right,py);ctx.stroke();ctx.fillStyle=colors.ink;ctx.fillText(fmt(n,format),pad.left-7,py+4);}
  const points=[];
  let x;
  if(kind==="scatter"){
    const maxx=Math.max(...rows.map(r=>Number(r[label])),1);
    x=(r,i)=>pad.left+Number(r[label])/maxx*w;
    ctx.textAlign="center";ctx.fillStyle=colors.ink;
    for(let i=0;i<=4;i++){ctx.fillText(fmt(maxx*i/4,"number"),pad.left+w*i/4,height-20);}
    ctx.fillText("Units sold",pad.left+w/2,height-4);
  }else{
    x=(_r,i)=>pad.left+(i+.5)*w/rows.length;
    const every=Math.max(1,Math.ceil(rows.length/Math.max(1,Math.floor(w/57))));
    rows.forEach((r,i)=>{if(i%every!==0&&i!==rows.length-1)return;const t=String(r[label]);ctx.fillStyle=colors.ink;ctx.textAlign="center";ctx.fillText(t.length>11?t.slice(0,10)+"…":t,x(r,i),height-20);});
  }
  if(kind==="line"){
    const gradient=ctx.createLinearGradient(0,pad.top,0,pad.top+h);gradient.addColorStop(0,"#655bd926");gradient.addColorStop(1,"#655bd900");
    ctx.beginPath();ctx.moveTo(x(rows[0],0),pad.top+h);rows.forEach((r,i)=>ctx.lineTo(x(r,i),y(Number(r[value]))));ctx.lineTo(x(rows.at(-1),rows.length-1),pad.top+h);ctx.closePath();ctx.fillStyle=gradient;ctx.fill();
    ctx.beginPath();rows.forEach((r,i)=>{if(i===0)ctx.moveTo(x(r,i),y(Number(r[value])));else ctx.lineTo(x(r,i),y(Number(r[value])));});ctx.strokeStyle=colors.accent;ctx.lineWidth=2.6;ctx.stroke();
  }
  rows.forEach((r,i)=>{
    const px=x(r,i),py=y(Number(r[value]));ctx.fillStyle=kind==="scatter"?"#655bd98c":colors.accent;
    if(kind==="bar"){const bw=Math.min(48,w/rows.length*.62), barH=pad.top+h-py; if(barH>0){ctx.beginPath();ctx.roundRect(px-bw/2,py,bw,barH,[Math.min(4,barH/2),Math.min(4,barH/2),0,0]);ctx.fill();}}
    else{ctx.beginPath();ctx.arc(px,py,kind==="scatter"?4:3,0,Math.PI*2);ctx.fill();}
    points.push({x:px,y:py,text:(kind==="scatter"?(r.description||r.stock_code||String(r[label]))+" · "+full(Number(r[label]),"number")+" units":String(r[label]))+" · "+full(Number(r[value]),format)});
  });
  canvas._points=points;
}
const observer=new ResizeObserver(entries=>entries.forEach(e=>draw(e.target)));
document.querySelectorAll(".chart").forEach(canvas=>{
  observer.observe(canvas);
  const wrapper=canvas.parentElement,tip=wrapper.querySelector(".chart-tooltip");
  canvas.addEventListener("pointermove",event=>{
    const box=canvas.getBoundingClientRect(),x=event.clientX-box.left,y=event.clientY-box.top;
    const points=canvas._points||[];let best=null,distance=Infinity;
    for(const p of points){const d=canvas.dataset.kind==="bar"?Math.abs(x-p.x):Math.hypot(x-p.x,y-p.y);if(d<distance){distance=d;best=p;}}
    if(!best||distance>60){tip.hidden=true;return;}
    tip.textContent=best.text;tip.hidden=false;tip.style.left=Math.max(0,Math.min(x+10,wrapper.clientWidth-tip.offsetWidth))+"px";tip.style.top=Math.max(0,y-33)+"px";
  });
  canvas.addEventListener("pointerleave",()=>tip.hidden=true);
});
document.querySelectorAll("[data-tab]").forEach(button=>button.addEventListener("click",()=>{
  document.querySelectorAll("[data-tab]").forEach(b=>{b.classList.toggle("current",b===button);b.setAttribute("aria-selected",String(b===button));});
  document.querySelectorAll(".tab-pane").forEach(p=>p.hidden=p.id!==button.dataset.tab);
  document.querySelectorAll(".tab-pane:not([hidden]) .chart").forEach(draw);
}));
document.querySelectorAll("form[data-confirm]").forEach(form=>form.addEventListener("submit",e=>{if(!window.confirm(form.dataset.confirm))e.preventDefault();}));
const menu=document.querySelector(".menu-toggle"),sidebar=document.querySelector(".sidebar");
const backdrop=document.querySelector(".nav-backdrop"),closeNav=document.querySelector(".sidebar-close");
function setMenu(open){
  if(!menu||!sidebar)return;
  sidebar.classList.toggle("open",open);
  if(backdrop)backdrop.classList.toggle("visible",open);
  menu.setAttribute("aria-expanded",String(open));
}
if(menu&&sidebar){
  menu.addEventListener("click",()=>setMenu(!sidebar.classList.contains("open")));
  if(closeNav)closeNav.addEventListener("click",()=>setMenu(false));
  if(backdrop)backdrop.addEventListener("click",()=>setMenu(false));
  document.addEventListener("keydown",e=>{if(e.key==="Escape")setMenu(false);});
}
