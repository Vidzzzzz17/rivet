"use strict";
const examples = {
  generics:{file:"square.rvt",code:"fn square[T](x: T): T\n    return x * x\nend\n\nlet number: i64 = 12\nsay square[i64](number)",output:"144",description:"A generic function specialized at compile time for i64."},
  ownership:{file:"memory.rvt",code:'let source = bytes_from("Hello")\nlet segment = slice_bytes(&source, 1, 4)\nlet target = buffer(5)\n\nsay copy_into(&mut target, 1, &segment, 0, len(segment))\nsay len(target)',output:"3\n5",description:"An owned byte slice and an exclusive, bounds-checked copy."},
  parallel:{file:"parallel.rvt",code:"fn work(n: i64): i64\n    return n * n\nend\n\nlet answers = parallel_pair(work, 3, work, 4)\nsay answers[0]\nsay answers[1]",output:"9\n16",description:"A joined OS worker and the calling thread compute independent scalar results."}
};
const setup = {
  windows:"git clone https://github.com/Vidzzzzz17/rivet.git\ncd rivet\npython -m rivet build examples/native.rvt -o demo.exe\n.\\demo.exe",
  unix:"git clone https://github.com/Vidzzzzz17/rivet.git\ncd rivet\npython -m rivet build examples/native.rvt -o demo\n./demo"
};
let activeExample="generics", activeOS="windows";
const code=document.getElementById("example-code"), output=document.getElementById("example-output"), setupCode=document.getElementById("setup-code");
function highlight(target,value){
  const re=/(#[^\n]*|"[^"\n]*"|\b(?:fn|return|end|let|say|mut|match|case|enum|if|else|for|in|requires|ensures)\b|\b(?:i64|i32|i16|u8|u16|u32|bool|str|bytes)\b|\b\d+\b)/g;
  let pos=0;
  const frag=document.createDocumentFragment();
  for(const m of value.matchAll(re)){
    frag.append(document.createTextNode(value.slice(pos,m.index)));
    const span=document.createElement("span");
    span.textContent=m[0];
    span.className=m[0].startsWith("#")?"comment":m[0].startsWith('"')?"str":/^\d/.test(m[0])?"num":/^(i64|i32|i16|u8|u16|u32|bool|str|bytes)$/.test(m[0])?"typ":"kw";
    frag.append(span);pos=m.index+m[0].length;
  }
  frag.append(document.createTextNode(value.slice(pos)));target.replaceChildren(frag);
}
function chooseExample(button){
  activeExample=button.dataset.example;
  const entry=examples[activeExample];
  document.querySelectorAll("[data-example]").forEach(tab=>{const selected=tab===button;tab.setAttribute("aria-selected",String(selected));tab.tabIndex=selected?0:-1;});
  document.getElementById("example-panel").setAttribute("aria-labelledby",button.id);
  document.getElementById("example-file").textContent=entry.file;
  highlight(code,entry.code);output.textContent=entry.output;document.getElementById("example-description").textContent=entry.description;
}
function chooseOS(button){
  activeOS=button.dataset.os;
  document.querySelectorAll("[data-os]").forEach(tab=>{const selected=tab===button;tab.setAttribute("aria-selected",String(selected));tab.tabIndex=selected?0:-1;});
  document.getElementById("os-panel").setAttribute("aria-labelledby",button.id);setupCode.textContent=setup[activeOS];
}
function bindTabs(selector,select){
  const tabs=Array.from(document.querySelectorAll(selector));
  tabs.forEach((tab,index)=>{
    tab.addEventListener("click",()=>select(tab));
    tab.addEventListener("keydown",e=>{
      let next;
      if(e.key==="ArrowRight")next=(index+1)%tabs.length;
      else if(e.key==="ArrowLeft")next=(index+tabs.length-1)%tabs.length;
      else if(e.key==="Home")next=0;
      else if(e.key==="End")next=tabs.length-1;
      else return;
      e.preventDefault();tabs[next].focus();select(tabs[next]);
    });
  });
}
bindTabs("[data-example]",chooseExample);bindTabs("[data-os]",chooseOS);
chooseExample(document.getElementById("tab-generics"));chooseOS(document.getElementById("tab-windows"));
let toastTimer;
function toast(message){
  const el=document.getElementById("toast");el.textContent=message;el.hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>el.hidden=true,2500);
}
async function copyText(value){
  if(navigator.clipboard&&window.isSecureContext){try{await navigator.clipboard.writeText(value);return true}catch{}}
  const ta=document.createElement("textarea");ta.value=value;ta.style.cssText="position:fixed;left:-10000px;top:0";document.body.append(ta);
  const old=document.activeElement;ta.select();let ok=false;try{ok=document.execCommand("copy")}catch{}ta.remove();old?.focus();return ok;
}
document.querySelectorAll("[data-copy]").forEach(button=>button.addEventListener("click",async()=>{
  const val=button.dataset.copy==="example"?examples[activeExample].code:setup[activeOS];
  if(await copyText(val)){toast("Copied to clipboard");button.classList.add("copied");const label=button.querySelector(".copy-label");if(label){label.textContent="Copied";setTimeout(()=>label.textContent="Copy",1500)}}else toast("Copy unavailable. Select the code to copy it manually.");
}));
