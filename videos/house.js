// Drawing helpers and steps, shared by every help video.
const SIGNS = {
  red: { words: "KEEP OUT", ink: "#fff", mark: "M-7-7L7 7M7-7L-7 7" },
  yellow: { words: "KNOCK FIRST", ink: "#23262f", mark: "M0-9V2M0 8V8.5" },
  green: { words: "COME IN", ink: "#fff", mark: "M-8 0L-2 7L8-7" },
};

// Every sign has a word and a mark, so color is never the only clue.
function sign(kind, x, y, scale = 1) {
  const { words, ink, mark } = SIGNS[kind], w = words.length * 13 + 66;
  return `<g transform="translate(${x} ${y}) scale(${scale})">
    <path d="M${-w / 3} 0L0-30L${w / 3} 0" fill="none" stroke="var(--ink)" stroke-width="3"/>
    <rect x="${-w / 2}" width="${w}" height="50" rx="7" fill="var(--${kind})" stroke="var(--ink)" stroke-width="3"/>
    <path d="${mark}" transform="translate(${-w / 2 + 26} 25)" fill="none" stroke="${ink}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>
    <text x="16" y="33" style="fill:${ink};font-size:21px;font-weight:700">${words}</text></g>`;
}

function door(x, y, w = 170, h = 300, id = "") {
  return `<g transform="translate(${x} ${y})">
    <rect x="-9" y="-9" width="${w + 18}" height="${h + 9}" fill="var(--ink)"/>
    <rect width="${w}" height="${h}" fill="#ffe9b8"/>
    <g class="leaf" id="${id}"><rect width="${w}" height="${h}" fill="var(--wood)"/>
      <rect x="${w * .14}" y="${h * .54}" width="${w * .72}" height="${h * .36}" fill="none" stroke="var(--wood-dark)" stroke-width="5"/>
      <circle cx="${w * .87}" cy="${h * .48}" r="7" fill="var(--ink)"/></g></g>`;
}

function robot(x, y, scale = 1, mouth = "M-12-130Q0-122 12-130") {  // x and y are between its feet
  return `<g transform="translate(${x} ${y}) scale(${scale})" stroke="var(--ink)" stroke-width="4" stroke-linecap="round">
    <path d="M-20-6V-30M20-6V-30M-32-4H-10M10-4H32" fill="none"/>
    <path d="M-42-86L-62-56M42-86L62-56" fill="none"/>
    <rect x="-42" y="-104" width="84" height="76" rx="18" fill="var(--robot)"/>
    <path d="M0-184V-200" /><circle cy="-206" r="7" fill="var(--yellow)"/>
    <rect x="-52" y="-184" width="104" height="74" rx="24" fill="#fff"/>
    <circle cx="-20" cy="-150" r="6" fill="var(--ink)"/><circle cx="20" cy="-150" r="6" fill="var(--ink)"/>
    <path d="${mouth}" fill="none"/></g>`;
}

const SAD = "M-12-126Q0-134 12-126";

const floor = (y = 560) => `<rect y="${y}" width="1280" height="${660 - y}" fill="var(--floor)"/>
  <path d="M0 ${y}H1280" stroke="var(--ink)" stroke-width="4"/>`;

// part("red-green", ...) shows from step "red" through step "green"; part("red", ...) only during it.
const part = (steps, content, kind = "") => `<g class="part ${kind}" data-steps="${steps}">${content}</g>`;

function play(steps, act = {}) {
  window.go = name => {
    const now = steps.indexOf(name);
    if (now < 0) throw Error(`There is no step called ${name}`);
    for (const e of document.querySelectorAll("[data-steps]")) {
      const [first, last = first] = e.dataset.steps.split("-").map(s => steps.indexOf(s));
      if (first < 0 || last < 0) throw Error(`Unknown step in ${e.dataset.steps}`);
      e.classList.toggle("on", first <= now && now <= last);
    }
    act[name]?.();
  };
}
const $ = id => document.getElementById(id);
const open = (id, yes = true) => $(id).classList.toggle("open", yes);
const move = (id, x, y = 0) => { $(id).style.transform = `translate(${x}px, ${y}px)`; };
const dim = (id, yes = true) => $(id).classList.toggle("dim", yes);

function person(x, y, color, name) {
  return `<g transform="translate(${x} ${y})" stroke="var(--ink)" stroke-width="4" stroke-linecap="round">
    <path d="M-16-4V-50M16-4V-50M-34-104L-54-66M34-104L54-66" fill="none"/>
    <path d="M-36-46V-96Q-36-122 0-122Q36-122 36-96V-46Z" fill="${color}"/>
    <circle cy="-152" r="32" fill="#fff"/><circle cx="-11" cy="-155" r="4" fill="var(--ink)"/><circle cx="11" cy="-155" r="4" fill="var(--ink)"/>
    <path d="M-9-141Q0-133 9-141" fill="none"/></g><text class="label" x="${x}" y="${y + 42}">${name}</text>`;
}

// Real pictures of the app. One shows at a time, and the camera moves over them.
const appShots = (names, width = 1250, height = 820) => `<g id="camera">${names.map(n =>
  `<image class="shot" id="${n}" href="${n}.png" width="${width}" height="${height}"/>`).join("")}<g id="marks"></g></g>`;
function show(name) {
  for (const e of document.querySelectorAll("#camera .shot")) e.classList.toggle("on", e.id === name);
}
function camera(scale, x = 0, y = 0) {  // x and y are the picture's point at the top left
  $("camera").style.transform = `scale(${scale}) translate(${-x}px, ${-y}px)`;
}
const frame = (x, y, w, h, gap, line) => `<rect class="frame" x="${x - gap}" y="${y - gap}" width="${w + 2 * gap}" height="${h + 2 * gap}" rx="${gap + 2}" fill="none" stroke="var(--yellow)" stroke-width="${line}"/>`;
function mark(x, y, w, h, gap = 6, line = 5) {
  $("marks").innerHTML = w ? frame(x, y, w, h, gap, line) : "";
}
// Wait until the camera stands still, so that a click lands where it should.
const settled = () => Promise.all($("camera").getAnimations().map(a => a.finished)).then(() => true);
// Where a point of a picture is on the page, for the pointer.
function spot(id, x, y) {
  const p = new DOMPoint(x, y).matrixTransform($(id).getScreenCTM());
  return [p.x, p.y];
}

// A window of the app, in front of the main window.
const dialog = (name, width, height, scale = .88) => `<g class="dialog" data-name="${name}">
  <rect width="1280" height="661" fill="#0008"/>
  <g transform="translate(${640 - width * scale / 2} ${330 - height * scale / 2}) scale(${scale})">
  <image id="${name}" href="${name}.png" width="${width}" height="${height}"/><g class="halo"></g></g></g>`;

// Show a picture. A window goes in front of the app, anything else replaces it.
function picture(name) {
  const front = document.querySelector(`.dialog[data-name="${name}"]`);
  for (const e of document.querySelectorAll(".dialog")) e.classList.toggle("on", e === front);
  if (!front) show(name);
}
// Frame something in a picture closely, without covering the text beside it.
function halo(name, x, y, w, h) {
  mark();
  const front = document.querySelector(`.dialog[data-name="${name}"] .halo`);
  if (!front) return mark(x, y, w, h, 1, 3);
  front.innerHTML = frame(x, y, w, h, 1, 3);
}

const title = (steps, words, y = 90) => part(steps, `<text class="title" x="640" y="${y}">${words}</text>`);
const note = (steps, words, y = 640) => part(steps, `<text class="note" x="640" y="${y}">${words}</text>`);
const finale = (words, more) => part("end", `<text class="title" x="640" y="300" style="font-size:64px">${words}</text>
  <text class="label" x="640" y="370" style="font-size:32px;fill:var(--quiet)">${more}</text>`);

// A house with a front door and rooms behind it. Rooms are [name, id].
function house(x, width, rooms, front = "front-door") {
  const step = (width - 190) / rooms.length;
  return `<rect x="${x}" y="170" width="${width}" height="390" fill="var(--wall)" stroke="var(--ink)" stroke-width="5"/>
    <path d="M${x - 34} 172L${x + width / 2} 50L${x + width + 34} 172Z" fill="#b8573f" stroke="var(--ink)" stroke-width="5"/>`
    + door(x + 14, 270, 150, 290, front)
    + rooms.map(([name, id], i) => door(x + 200 + i * step, 300, 140, 260, id)
      + `<text class="label" x="${x + 270 + i * step}" y="${600}">${name}</text>`).join("");
}

const EYE = `<path d="M-46 0Q0-46 46 0Q0 46-46 0Z"/><circle r="13" fill="var(--ink)"/>`;
const PENCIL = `<path d="M-36 36L-28 8L22-42L42-22L-8 28ZM8-28L28-8"/>`;
const ability = (x, icon, words) => `<g transform="translate(${x} 300)"><circle r="88" fill="var(--wall)" stroke="var(--ink)" stroke-width="4"/>
  <g transform="scale(1.15)" fill="none" stroke="var(--ink)" stroke-width="6" stroke-linejoin="round" stroke-linecap="round">${icon}</g><text class="label" y="136">${words}</text></g>`;
const refused = x => `<g transform="translate(${x} 300)" fill="none" stroke-linecap="round"><path d="M-62-62L62 62" stroke="var(--wall)" stroke-width="22"/><path d="M-62-62L62 62" stroke="var(--red)" stroke-width="13"/></g>`;
const granted = x => `<g transform="translate(${x + 66} 234)"><circle r="26" fill="var(--green)"/><path d="M-11 1L-3 10L12-9" fill="none" stroke="#fff" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/></g>`;
