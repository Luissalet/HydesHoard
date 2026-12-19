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
  const bottom=height-24, centre=bottom/2;
  c.fillStyle="#a88aff25";
  c.fillRect(left,0,right-left,bottom);
  const step=[500,1000,2000,5000,10000,30000].find(n=>n*width/duration>=60) || 60000;
  c.font='11px Consolas, monospace';
  for(let ms=0;ms<duration;ms+=step/5) {
    const x=Math.round(ms*width/duration), major=ms%step===0;
    c.fillStyle=major?"#ffffff14":"#ffffff25";
    c.fillRect(x,major?0:bottom-4,1,major?bottom:4);
    if (major && x<width-21) {
      c.fillStyle="#a2a3ae";
      c.textAlign=x===0?"left":"center";
      c.fillText(clock(ms)+(step<1000?(ms%1000?".5":".0"):""),x,height-5);
    }
  }
  const count=Math.floor(width/3);
  const peaks=new Float32Array(count);
  let max=.001;
  for (let i=0;i<samples.length;i++) {
    const bin=Math.floor(i*count/samples.length);
    peaks[bin]=Math.max(peaks[bin],Math.abs(samples[i]));
    max=Math.max(max,peaks[bin]);
  }
  for(let i=0;i<count;i++) {
    const x=(i+.5)*width/count, size=Math.max(1,centre*.9*Math.sqrt(peaks[i]/max));
    c.fillStyle=x>=left && x<right?"#c5adff":"#85899a";
    c.fillRect(x-1,centre-size,2,size*2);
  }
  c.fillStyle="#ba9cfa";
  for(const x of [left,right]) c.fillRect(Math.min(width-1,x),0,1,bottom);
}

export function waveform($,t,inform) {
  const audio=$("reference"), seek=$("seek"), canvas=$("wave"), toggle=$("play");
  let id, request, samples, duration=0, bounds=[0,0], frame, end, objectURL;
  const paint=()=>draw(canvas,samples,duration,bounds);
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
    select(region){ bounds=region; paint(); },
    close(){
      observer.disconnect();
      audio.onplay=audio.onpause=audio.onseeked=null;
      clear();
    }
  };
}
