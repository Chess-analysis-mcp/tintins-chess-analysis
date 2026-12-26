// The graph of both sides' chances throughout the game.
import { evaluation } from "./review.js";
import { $, clamp } from "./util.js";

const WIDTH = 1000;
const HEIGHT = 100;
const LIGHT = "rgba(236,234,228,0.22)"; // White
const DARK = "rgba(0,0,0,0.45)"; // Black
const DOTS = { brilliant: "#20d8c6", inaccuracy: "#e0a800", mistake: "#e08000", blunder: "#dd3333" };

let nodes = []; // what is drawn

// Like the evaluation bar, the side at the `bottom` of the board fills from the bottom. A game without
// evaluations yet is a flat line, with `note` on it.
export function renderGraph(timeline, index, bottom, note = "") {
  nodes = timeline;
  const svg = $("graph");
  if (nodes.length < 2) return void (svg.innerHTML = "");
  svg.setAttribute("viewBox", `0 0 ${WIDTH} ${HEIGHT}`);
  const x = (i) => ((i / (nodes.length - 1)) * WIDTH).toFixed(1);
  const y = (i) => {
    const white = nodes[i].win_white ?? 50;
    return (HEIGHT - ((bottom === "white" ? white : 100 - white) / 100) * HEIGHT).toFixed(1);
  };
  const point = (i) => `${x(i)},${y(i)}`;
  const curve = nodes.map((_, i) => point(i)).join(" L");
  const dots = nodes.filter((node) => DOTS[node.classification]).map(({ node, classification }) =>
    `<circle cx="${x(node + 1)}" cy="${y(node + 1)}" r="3.5" fill="${DOTS[classification]}" vector-effect="non-scaling-stroke"/>`);

  svg.innerHTML =
    `<rect x="0" y="0" width="${WIDTH}" height="${HEIGHT}" fill="#121418"/>` +
    `<path d="M0,0 L${curve} L${WIDTH},0 Z" fill="${bottom === "white" ? DARK : LIGHT}"/>` +
    `<path d="M0,${HEIGHT} L${curve} L${WIDTH},${HEIGHT} Z" fill="${bottom === "white" ? LIGHT : DARK}"/>` +
    `<line x1="0" y1="${HEIGHT / 2}" x2="${WIDTH}" y2="${HEIGHT / 2}" stroke="#4a4843" stroke-width="1" stroke-dasharray="4 4" vector-effect="non-scaling-stroke"/>` +
    (nodes.some((node) => node.win_white != null)
      ? `<path d="M${curve}" fill="none" stroke="#e8e6e3" stroke-width="1.5" vector-effect="non-scaling-stroke"/>`
      : "") +
    dots.join("") +
    `<line x1="${x(index)}" y1="0" x2="${x(index)}" y2="${HEIGHT}" stroke="#3194ff" stroke-width="1" vector-effect="non-scaling-stroke"/>` +
    `<circle cx="${x(index)}" cy="${y(index)}" r="4" fill="#3194ff" vector-effect="non-scaling-stroke"/>` +
    `<text x="${WIDTH / 2}" y="${HEIGHT / 2 - 4}" fill="#9c9890" font-size="9" text-anchor="middle" ` +
    `vector-effect="non-scaling-stroke">${note}</text>`;
}

function label(i) {
  if (!i) return "the start";
  const move = nodes[i - 1];
  return `${move.move_number}${move.color === "white" ? "." : "…"} ${move.move_san}`;
}

// `onPick(i)` is called with the number of half-moves played at the point clicked.
export function initGraph(onPick) {
  const graph = $("graph");
  const at = (event) => {
    const box = graph.getBoundingClientRect();
    const left = clamp(event.clientX - box.left, 0, box.width);
    return { left, width: box.width, i: Math.round((left / box.width) * (nodes.length - 1)) };
  };
  graph.onclick = (event) => { if (nodes.length > 1) onPick(at(event).i); };
  graph.onpointermove = (event) => {
    const { left, width, i } = at(event);
    if (!nodes[i]) return;
    const tip = $("graph-tip");
    tip.textContent = label(i) + " · " + evaluation(nodes[i]);
    tip.hidden = false;
    tip.style.left = clamp(left, tip.offsetWidth / 2, width - tip.offsetWidth / 2) + "px";
  };
  graph.onpointerleave = () => { $("graph-tip").hidden = true; };
}
