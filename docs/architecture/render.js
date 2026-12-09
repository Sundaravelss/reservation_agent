// SVG renderer for offline exports, loaded into an empty Chromium document.
const colors={data:["#eaf2fe","#4473b2"],agent:["#e9edf9","#536dac"],model:["#f1ecfa","#8c6db1"],guard:["#e8f4ee","#47846a"],human:["#fff3dc","#a97730"],stop:["#f9eded","#ac6868"],observe:["#edf2f6","#688398"]};
const svgNS="http://www.w3.org/2000/svg";
function element(tag,attrs={},text=null,svg=false){const e=svg?document.createElementNS(svgNS,tag):document.createElement(tag);for(const [k,v] of Object.entries(attrs))e.setAttribute(k,v);if(text!==null)e.textContent=text;return e}
const S=(tag,attr={},text=null)=>element(tag,attr,text,true);
const H=(tag,attr={},text=null)=>element(tag,attr,text);
function add(parent,...children){parent.append(...children);return parent}
function buildSvg(p, lang) {
 const svg=S("svg",{xmlns:svgNS,viewBox:"0 0 1240 "+p.height,role:"group","aria-labelledby":p.id+"-title "+p.id+"-desc"});
 add(svg,S("title",{id:p.id+"-title"},p.title),S("desc",{id:p.id+"-desc"},p.summary));
 const defs=add(S("defs"),S("style",{},"text{font-family:Inter,Segoe UI,Arial,sans-serif;fill:#152032}.wire{stroke:#748397;fill:none;stroke-width:1.75;stroke-linecap:round;stroke-linejoin:round}.edge-label{fill:#4a586b;font-size:12px;font-weight:600;paint-order:stroke;stroke:#fff;stroke-width:6;stroke-linejoin:round}.section-label{font-size:13px;font-weight:650;fill:#56687d}.node-title{font-size:18px;font-weight:700;letter-spacing:-.35px}.node-copy{font-size:14px;fill:#35465a}.node-status{font-size:10px;font-weight:700;letter-spacing:.8px;fill:#4e5968}.box{stroke-width:1.65}"));
 const arrow=add(S("marker",{id:"arr-"+p.id,markerWidth:7,markerHeight:7,refX:6,refY:3.5,orient:"auto",markerUnits:"strokeWidth"}),S("path",{d:"M0 0L6 3.5L0 7Z",fill:"#748397"}));add(svg,add(defs,arrow),S("rect",{x:0,y:0,width:1240,height:p.height,fill:"white"}));
 for(const e of p.edges){const attrs={d:e.path,class:"wire","data-from":e.from,"data-to":e.to,"marker-end":"url(#arr-"+p.id+")"};if(e.dashed)attrs["stroke-dasharray"]="5 5";add(svg,S("path",attrs))}
 for(const e of p.edges){if(e.label)add(svg,S("text",{x:e.x,y:e.y,"text-anchor":"middle",class:"edge-label"},e.label))}
 for(const [x,y,t] of p.labels)add(svg,S("text",{x,y,class:"section-label"},t));
 for(const n of p.nodes){
  const [fill,stroke]=colors[n.kind];const g=S("g",{class:"node","data-node":n.id,transform:"translate("+n.x+" "+n.y+")",role:"button",tabindex:0,"aria-label":n.name+" · "+n.status,"aria-pressed":false});
  add(g,S("title",{},n.name+" · "+n.detail),S("rect",{class:"box",width:n.w,height:n.h,rx:9,fill,stroke,...(n.status===p.legend[2][0]?{"stroke-dasharray":"5 3"}:{})}));
  const long=n.w>400;
  add(g,S("text",{x:14,y:18,class:"node-status"},n.status.toLocaleUpperCase(lang)),S("text",{x:14,y:41,class:"node-title"},n.name),S("text",{x:long?358:14,y:long?36:61,class:"node-copy"},n.line1),S("text",{x:long?678:14,y:long?36:77,class:"node-copy"},n.line2));
  if(long)add(g,S("text",{x:14,y:67,class:"node-copy"},(lang==="en" ? "Each turn links the model provider, tools used and resulting decision." : "Chaque tour relie le fournisseur de modèle, les outils utilisés et la décision prise.")));
  add(svg,g);
 }
 return svg;
}
function exportedSvg(p,lang){
 const svg=buildSvg(p,lang);
 const out=S("svg",{xmlns:svgNS,width:1240,height:p.height+136,viewBox:"0 0 1240 "+(p.height+136),role:"img","aria-label":p.title});
 add(out,S("title",{},p.title),S("desc",{},p.summary),S("rect",{width:1240,height:p.height+136,fill:"#fff"}),S("rect",{width:1240,height:80,fill:"#101724"}),S("text",{x:32,y:21,style:"fill:#c2d3f0;font:600 12px Arial,sans-serif"},(lang==="en" ? "MEETINGS & EVENTS" : "RÉUNIONS & ÉVÉNEMENTS")),S("text",{x:32,y:57,style:"fill:white;font:700 29px Arial,sans-serif"},p.title));
 const embedded=svg.cloneNode(true);embedded.setAttribute("y",80);embedded.setAttribute("width",1240);embedded.setAttribute("height",p.height);embedded.querySelectorAll("[tabindex]").forEach(n=>{n.removeAttribute("tabindex");n.removeAttribute("role");n.removeAttribute("aria-pressed");n.setAttribute("class","node")});embedded.querySelectorAll(".chosen-edge").forEach(n=>n.classList.remove("chosen-edge"));add(out,embedded);
 add(out,S("text",{x:32,y:p.height+110,style:"font:14px Arial,sans-serif;fill:#35465a"},(lang==="en" ? "Tested · verified in this project     Partial · integration work remains     Planned · proposed design" : "Exercé : comportement vérifié sur le projet   ·   Partiel : une intégration reste à réaliser   ·   Cible : conception proposée")));
 return new XMLSerializer().serializeToString(out);
}
