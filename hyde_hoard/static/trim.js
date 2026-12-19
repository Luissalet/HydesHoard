// Each native thumb has its own lane, so very short spans can still be adjusted by touch.
export function handles(key,t) {
  return [t("Inicio","Start"),t("Fin","End")].map((label,i)=>`
    <div class="trim-edge" data-end="${i}">
      <input id="st-${key}Bound${i}" aria-label="${label}" type="range" min="0" step="1">
      <span class="trim-pin" aria-hidden="true"><span id="st-${key}Time${i}"></span></span>
    </div>`).join("");
}

export function positionHandles($,key,bounds,length) {
  bounds.forEach((value,i)=>{
    const slider=$(key+"Bound"+i);
    const text=(value/1000).toFixed(3)+" s";
    slider.max=length;
    slider.value=value;
    slider.setAttribute("aria-valuetext",text);
    slider.parentElement.style.setProperty("--at",value*100/length+"%");
    slider.parentElement.dataset.side=value>length*.75?"left":value<length*.25?"right":"center";
    $(key+"Time"+i).textContent=text;
  });
}

export function bindHandles($,key,bounds,length,changed) {
  for (const i of [0,1]) {
    const slider=$(key+"Bound"+i);
    slider.oninput=()=>{
      bounds[i]=i?Math.max(bounds[0]+80,+slider.value):Math.min(bounds[1]-80,+slider.value);
      positionHandles($,key,bounds,length);
      changed();
    };
  }
  positionHandles($,key,bounds,length);
}
