import { bindHandles } from "./trim.js";
import { icon } from "./studio-icons.js";

function clock(ms, precise=false) {
  const seconds=Math.floor(ms/1000);
  return Math.floor(seconds/60)+":"+String(seconds%60).padStart(2,"0")+(precise?"."+Math.floor(ms%1000/100):"");
}

// Render the waveform once per resize or selection. Playback only moves the cursor.
function draw(canvas,samples,duration,[a,b]) {
  const width=canvas.clientWidth, height=canvas.clientHeight, ratio=window.devicePixelRatio || 1;
  if (!width || !height || !samples) return;
  canvas.width=Math.round(width*ratio);
  canvas.height=Math.round(height*ratio);
  const c=canvas.getContext("2d");
  c.scale(ratio,ratio);
  const left=a*width/duration, right=b*width/duration;
  const styles=getComputedStyle(canvas);
  const gold=styles.getPropertyValue("--hoard-accent").trim();
  const bottom=height-24, centre=bottom/2;
  c.fillStyle=styles.getPropertyValue("--selection").trim();
  c.fillRect(left,0,right-left,bottom);
  const step=[500,1000,2000,5000,10000,30000].find(n=>n*width/duration>=60) || 60000;
  c.font='12px "Source Sans 3", sans-serif';
  for(let ms=0;ms<duration;ms+=step/5) {
    const x=Math.round(ms*width/duration), major=ms%step===0;
    c.fillStyle=major?"#c4d2e013":"#c4d2e035";
    c.fillRect(x,major?0:bottom-4,1,major?bottom:4);
    if (major && x<width-21) {
      c.fillStyle="#a4afba";
      c.textAlign=x===0?"left":"center";
      c.fillText(clock(ms)+(step<1000?(ms%1000?".5":".0"):""),x,height-5);
    }
  }
  const count=Math.max(1,Math.floor(width/2.45));
  const peaks=new Float32Array(count), energy=new Float32Array(count);
  let max=.001;
  for (let i=0;i<samples.length;i++) {
    const bin=Math.floor(i*count/samples.length);
    peaks[bin]=Math.max(peaks[bin],Math.abs(samples[i]));
    energy[bin]+=samples[i]*samples[i];
    max=Math.max(max,peaks[bin]);
  }
  c.lineWidth=1.55;
  c.lineCap="round";
  function bar(x,size,color) {
    c.strokeStyle=color;
    c.beginPath();
    c.moveTo(x,centre-size);
    c.lineTo(x,centre+size);
    c.stroke();
  }
  for(let i=0;i<count;i++) {
    const x=(i+.5)*width/count, selected=x>=left && x<right;
    const peak=centre*.91*(peaks[i]/max)**.68;
    const inner=centre*.91*Math.sqrt(energy[i]*count/samples.length)/max;
    bar(x,Math.max(.4,peak),selected?gold:"#8495a7");
    if (inner>1) bar(x,Math.min(inner*1.35,peak),selected?"#fff0cc":"#b3c2cf");
  }
}

export function waveform($,t,inform) {
  const audio=$("reference"), seek=$("seek"), canvas=$("wave"), toggle=$("play");
  let id, request, samples, duration=0, bounds=[0,0], frame, end, objectURL;
  const paint=()=>draw(canvas,samples,duration,bounds);
  function select(region) {
    bounds=[...region];
    $("adjusted").hidden=true;
    bindHandles($,"preview",bounds,duration,()=>{
      audio.pause();
      $("adjusted").hidden=false;
      paint();
    });
    $("restoreSpan").onclick=()=>{ audio.pause(); select(region); };
    paint();
  }
  const observer=new ResizeObserver(paint);
  observer.observe(canvas);
  function update() {
    cancelAnimationFrame(frame);
    const ms=Math.round(audio.currentTime*1000);
    if (end && ms>=end) audio.pause();
    const pos=Math.min(duration,ms);
    seek.value=pos;
    seek.setAttribute("aria-valuetext",clock(pos,true));
    $("cursor").style.left=(pos*100/(duration||1))+"%";
    $("elapsed").textContent=clock(pos,true);
    if (!audio.paused) frame=requestAnimationFrame(update);
  }
  function state() {
    if(audio.paused) end=0;
    toggle.innerHTML=icon(audio.paused?"play":"pause");
    toggle.setAttribute("aria-label",audio.paused?t("Reproducir frase","Play sentence"):t("Pausa","Pause"));
    update();
  }
  audio.onplay=audio.onpause=state;
  audio.onseeked=update;
  seek.oninput=()=>{
    end=0;
    audio.currentTime=Number(seek.value)/1000;
    update();
  };
  function play(start,stop) {
    end=stop;
    if (start!=null) audio.currentTime=start/1000;
    audio.play().catch(err=>{
      if(err.name!=="AbortError") inform(t("No se pudo reproducir la frase.","Cannot play the sentence."),true);
    });
  }
  toggle.onclick=()=>audio.paused?play(audio.ended?0:null):audio.pause();
  $("hearWord").onclick=()=>play(...bounds);
  $("speed").onchange=()=>{
    audio.defaultPlaybackRate=audio.playbackRate=Number($("speed").value);
  };
  function clear() {
    request?.abort();
    audio.pause();
    cancelAnimationFrame(frame);
    audio.removeAttribute("src");
    audio.load();
    if (objectURL) URL.revokeObjectURL(objectURL);
    id=objectURL=samples=null;
    $("auditionBounds").hidden=true;
    canvas.width=0;
  }
  async function load(example,src) {
    if (id===example?.id && id) return;
    clear();
    if (!example) return;
    id=example.id;
    seek.max=duration=example.duration;
    $("duration").textContent=clock(duration,true);
    seek.disabled=toggle.disabled=$("hearWord").disabled=true;
    $("waveStatus").textContent=t("Cargando audio…","Loading audio…");
    state();
    request=new AbortController();
    const {signal}=request;
    try {
      const response=await fetch(src,{signal});
      if (!response.ok) throw Error();
      const blob=await response.blob();
      if (signal.aborted) return;
      audio.src=objectURL=URL.createObjectURL(blob);
      seek.disabled=toggle.disabled=$("hearWord").disabled=false;
      const buffer=await new OfflineAudioContext(1,1,12000).decodeAudioData(await blob.arrayBuffer());
      if (signal.aborted) return;
      samples=buffer.getChannelData(0);
      $("waveStatus").textContent="";
      $("auditionBounds").hidden=false;
      paint();
    } catch {
      if (signal.aborted) return;
      id=null;
      $("waveStatus").textContent=objectURL?t("Onda no disponible. ","Waveform unavailable. "):
        t("No se pudo cargar el audio. ","Audio unavailable. ");
      const retry=document.createElement("button");
      retry.type="button";
      retry.textContent=t("Reintentar","Retry");
      retry.onclick=()=>load(example,src);
      $("waveStatus").append(retry);
    }
  }
  return {
    load,
    select,
    close(){
      observer.disconnect();
      audio.onplay=audio.onpause=audio.onseeked=null;
      clear();
    }
  };
}
