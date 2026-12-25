const F = "../../multiace/web/frontend/img/";
const box = (e, x, y, w, h) => { e.style.cssText += `;position:absolute;left:${x}px;top:${y}px;width:${w}px;` + (h ? `height:${h}px;` : ""); return e; };
const pic = document.getElementById("pic");
function image(n, x, y, w, h, to = pic) { const i = new Image(); i.src = F + n + ".webp"; box(i, x, y, w, h); to.appendChild(i); return i; }
// one ACE unit with coloured spools; null = empty slot
function unit(x, y, w, colours, to = pic) {
  const k = w / 1090, s = [[95, 107, 216, 296], [328, 107, 213, 296], [557, 107, 215, 296], [784, 107, 224, 296]];
  image("ace", x, y, w, 688 * k, to);
  colours.forEach((c, i) => { if (!c) return; const d = document.createElement("div"); d.className = "spool"; box(d, x + s[i][0] * k, y + s[i][1] * k, s[i][2] * k, s[i][3] * k);
    d.style.setProperty("--m", `url(${F}spool${i + 1}.webp)`); d.innerHTML = `<img src="${F}spool${i + 1}.webp"><i style="background:${c}"></i>`; to.appendChild(d); });
  return [193, 428, 662, 896].map(v => x + v * k);
}
