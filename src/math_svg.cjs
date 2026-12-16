const fs = require("node:fs");
const { mathjax } = require("mathjax-full/js/mathjax.js");
const { TeX } = require("mathjax-full/js/input/tex.js");
const { SVG } = require("mathjax-full/js/output/svg.js");
const { liteAdaptor } = require("mathjax-full/js/adaptors/liteAdaptor.js");
const { RegisterHTMLHandler } = require("mathjax-full/js/handlers/html.js");
require("mathjax-full/js/input/tex/ams/AmsConfiguration.js");
require("mathjax-full/js/input/tex/mathtools/MathtoolsConfiguration.js");

const adaptor = liteAdaptor();
RegisterHTMLHandler(adaptor);
const document = mathjax.document("", {
  InputJax: new TeX({ packages: ["base", "ams", "mathtools"], maxBuffer: 8000,
                     formatError: (_, error) => { throw error; } }),
  OutputJax: new SVG({ fontCache: "none" }),
});

function typeset(latex, color) {
  let source = latex.trim();
  while (source.startsWith("$") && source.endsWith("$") && source.length > 2)
    source = source.slice(1, -1);
  if (source.startsWith("\\(") && source.endsWith("\\)")) source = source.slice(2, -2);
  // An OCR fragment can end in a bare escape after the last glyph.
  source = source.replace(/\\$/, "");
  source = source.replace(/\\tag\{(\d{1,4}[a-z]?)\}$/i, "\\qquad\\text{($1)}");
  if (!source || source.length > 8000 || !/^#[\da-f]{6}$/i.test(color)) return null;
  try {
    const node = document.convert(source, { display: false, em: 17, ex: 8, containerWidth: 1200 });
    const svg = adaptor.firstChild(node);
    const viewBox = adaptor.getAttribute(svg, "viewBox").split(/\s+/).map(Number);
    if (viewBox.length !== 4 || !viewBox.every(Number.isFinite) || viewBox[2] <= 0 || viewBox[3] <= 0) return null;
    const scale = Math.min(.017, 850 / viewBox[2], 165 / viewBox[3]);
    adaptor.setAttribute(svg, "width", String(Math.max(1, Math.ceil(viewBox[2] * scale))));
    adaptor.setAttribute(svg, "height", String(Math.max(1, Math.ceil(viewBox[3] * scale))));
    adaptor.removeAttribute(svg, "style");
    return adaptor.outerHTML(svg).replace(/currentColor/g, color);
  } catch {
    return null;
  }
}

const requests = JSON.parse(fs.readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(requests.map(([latex, color]) => typeset(latex, color))));
