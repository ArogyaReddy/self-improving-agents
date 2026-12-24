#!/usr/bin/env node
// md2html: convert Markdown docs to self-contained, styled HTML. Zero LLM tokens.
// Usage: node tools/md2html.mjs docs/*.md      (writes docs/html/<name>.html)
//        node tools/md2html.mjs --watch docs   (re-converts on save)
import { marked } from "marked";
import fs from "node:fs";
import path from "node:path";


marked.use({ gfm: true });

// Post-process plain marked output (no renderer overrides = stable across marked versions).
function enhance(html) {
  // ```mermaid blocks -> <pre class="mermaid"> (browser decodes entities via textContent)
  html = html.replace(/<pre><code class="language-mermaid">([\s\S]*?)<\/code><\/pre>/g, '<pre class="mermaid">$1</pre>');
  // GitHub alerts: > [!NOTE] ...
  html = html.replace(/<blockquote>\s*<p>\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*/gi,
    (_, k) => `<blockquote class="alert ${k.toLowerCase()}"><p><b>${k.toUpperCase()}</b> `);
  return html;
}

const CSS = `body{font:15px/1.6 -apple-system,Segoe UI,Roboto,sans-serif;max-width:980px;margin:2rem auto;padding:0 1.2rem;color:#1f2328}
h1,h2,h3{line-height:1.25}h1{border-bottom:2px solid #d0d7de;padding-bottom:.3em}h2{border-bottom:1px solid #d0d7de;padding-bottom:.25em;margin-top:2em}
table{border-collapse:collapse;width:100%;margin:1em 0;font-size:14px}th,td{border:1px solid #d0d7de;padding:6px 10px;vertical-align:top}th{background:#f6f8fa;text-align:left}tr:nth-child(even) td{background:#fbfcfd}
code{background:#eff1f3;padding:.1em .35em;border-radius:4px;font-size:90%}pre{background:#f6f8fa;padding:12px;border-radius:6px;overflow:auto}pre code{background:none;padding:0}
blockquote{margin:1em 0;padding:.4em 1em;border-left:4px solid #d0d7de;color:#57606a}
.alert{color:#1f2328;border-radius:4px}.note{border-color:#0969da;background:#ddf4ff}.tip{border-color:#1a7f37;background:#dafbe1}.important{border-color:#8250df;background:#fbefff}.warning{border-color:#9a6700;background:#fff8c5}.caution{border-color:#cf222e;background:#ffebe9}
img{max-width:100%;border-radius:6px}pre.mermaid{background:none;text-align:center}
nav.toc{background:#f6f8fa;border:1px solid #d0d7de;border-radius:6px;padding:.6em 1.2em;font-size:14px}nav.toc a{text-decoration:none}
@media print{nav.toc{display:none}body{max-width:none}}`;

function toc(md) {
  const items = [...md.matchAll(/^##\s+(.+)$/gm)].map(([, t]) => {
    const id = t.toLowerCase().replace(/[^\w\s-]/g, "").trim().replace(/\s+/g, "-");
    return `<li><a href="#${id}">${t.replace(/[`*]/g, "")}</a></li>`;
  });
  return items.length > 2 ? `<nav class="toc"><b>Contents</b><ol>${items.join("")}</ol></nav>` : "";
}

function convert(file) {
  const md = fs.readFileSync(file, "utf8");
  const title = (md.match(/^#\s+(.+)$/m) || [, path.basename(file)])[1];
  let body = enhance(marked.parse(md));
  body = body.replace(/<h2>(.+?)<\/h2>/g, (_, t) => {
    const id = t.replace(/<[^>]+>/g, "").toLowerCase().replace(/[^\w\s-]/g, "").trim().replace(/\s+/g, "-");
    return `<h2 id="${id}">${t}</h2>`;
  });
  body = body.replace(/(src=")(?!https?:|\/|data:)/g, "$1../"); // images relative to docs/
  body = body.replace(/(<\/h1>)/, `$1${toc(md)}`);
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${title.replace(/[`*]/g, "")}</title><style>${CSS}</style></head><body>${body}
<script type="module">import m from "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs";m.initialize({startOnLoad:true,theme:"neutral"});</script>
</body></html>`;
  const outDir = path.join(path.dirname(file), "html");
  fs.mkdirSync(outDir, { recursive: true });
  const out = path.join(outDir, path.basename(file, ".md") + ".html");
  fs.writeFileSync(out, html);
  console.log(`${file} -> ${out}`);
}

const args = process.argv.slice(2);
if (args[0] === "--watch") {
  const dir = args[1] || "docs";
  fs.readdirSync(dir).filter((f) => f.endsWith(".md")).forEach((f) => convert(path.join(dir, f)));
  fs.watch(dir, (_, f) => f && f.endsWith(".md") && convert(path.join(dir, f)));
  console.log(`watching ${dir}/*.md`);
} else {
  if (!args.length) { console.error("usage: md2html.mjs <file.md ...> | --watch <dir>"); process.exit(1); }
  args.forEach(convert);
}
