#!/usr/bin/env node
/*
 * Builds src/las/las-forms.css: LAS's own styles for its New loan application and New drawdown forms
 * (src/las/src, copied from Loans-Against-Securities), scoped to `.las-scope` so they style only those
 * forms and never another portal screen (human, 2026-11-16: "replicate the forms exactly").
 *
 *   node scripts/las-forms-css.mjs [path to Loans-Against-Securities]
 *
 * What is kept, in LAS's own load order (src/main.jsx):
 *   - every rule whose selector uses only classes the copied components use (each selector of a list is
 *     kept or dropped on its own), from any LAS stylesheet;
 *   - from LAS's base sheets (tokens, base, components, motion, app, uniform), the rules with no class at
 *     all: the variables (:root), the element defaults (input, select, button, label, table…);
 *   - the @keyframes those rules animate with; @media / @supports around kept rules.
 * Every selector is prefixed: `.las-scope S`, and for the dialog, pick-list and tooltip roots (which carry
 * the class themselves, drawn at the end of <body>) also `ROOT.las-scope …`. :root / html / body become
 * `.las-scope` itself, so LAS's variables and defaults hold inside the forms only.
 */
import { readFileSync, readdirSync, writeFileSync, statSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const portal = path.resolve(here, '..')
const las = path.resolve(process.argv[2] || path.join(portal, '..', '..', 'NEW LAS-APPLICATION', 'Loans-Against-Securities'))
const styles = path.join(las, 'src', 'styles')
const ORDER = ['tokens.css', 'base.css', 'components.css', 'layout.css', 'pages.css', 'motion.css', 'login.css', 'app.css', 'reports.css', 'vendorRequest.css', 'customerQueue.css', 'reportingTheme.css', 'uniform.css', 'tableLayouts.css']
const BASE = new Set(['tokens.css', 'base.css', 'components.css', 'motion.css', 'app.css', 'uniform.css'])
const ROOTS = ['overlay', 'combo-panel', 'tooltip']
const SCOPE = '.las-scope'

// The class names the copied components can render: every word of every string literal in them.
const used = new Set([SCOPE.slice(1)])
const walk = (dir) => readdirSync(dir).flatMap((f) => (statSync(path.join(dir, f)).isDirectory() ? walk(path.join(dir, f)) : [path.join(dir, f)]))
for (const file of walk(path.join(portal, 'src', 'las', 'src')).filter((f) => /\.jsx?$/.test(f))) {
  const src = readFileSync(file, 'utf8')
  for (const [, lit] of src.matchAll(/["'`]([^"'`\n]{1,300})["'`]/g))
    for (const word of lit.split(/\s+/)) if (/^[a-z][a-z0-9_-]*$/i.test(word)) used.add(word)
}

/* A stylesheet → [{ type: 'rule', selector, body } | { type: 'at', prelude, children?, body? }]. */
function parse(css) {
  css = css.replace(/\/\*[\s\S]*?\*\//g, '')
  let i = 0
  const block = () => {
    const out = []
    while (i < css.length) {
      const start = i
      let depth = 0
      let head = ''
      while (i < css.length && !(css[i] === '{' || css[i] === '}' || (css[i] === ';' && depth === 0))) {
        if (css[i] === '"' || css[i] === "'") {
          const q = css[i++]
          while (i < css.length && css[i] !== q) i += css[i] === '\\' ? 2 : 1
        }
        if (css[i] === '(') depth++
        if (css[i] === ')') depth--
        i++
      }
      head = css.slice(start, i).trim()
      if (i >= css.length) break
      if (css[i] === '}') {
        i++
        return out
      }
      if (css[i] === ';') {
        i++
        if (head) out.push({ type: 'at', prelude: head, body: null })
        continue
      }
      i++ // '{'
      if (head.startsWith('@')) {
        const name = head.slice(1).split(/[\s(]/)[0]
        if (['media', 'supports', 'layer', 'container'].includes(name)) out.push({ type: 'at', prelude: head, children: block() })
        else out.push({ type: 'at', prelude: head, body: raw() })
      } else out.push({ type: 'rule', selector: head, body: raw() })
    }
    return out
  }
  const raw = () => {
    const start = i
    let depth = 1
    while (i < css.length && depth) {
      if (css[i] === '{') depth++
      if (css[i] === '}') depth--
      i++
    }
    return css.slice(start, i - 1).trim()
  }
  return block()
}

const splitList = (sel) => {
  const parts = []
  let depth = 0
  let cur = ''
  for (const ch of sel) {
    if (ch === '(' || ch === '[') depth++
    if (ch === ')' || ch === ']') depth--
    if (ch === ',' && depth === 0) {
      parts.push(cur.trim())
      cur = ''
    } else cur += ch
  }
  if (cur.trim()) parts.push(cur.trim())
  return parts
}
const classesOf = (sel) => [...sel.replace(/\[[^\]]*\]/g, '').matchAll(/\.([a-zA-Z_][\w-]*)/g)].map((m) => m[1])
const keep = (sel, base) => {
  const cls = classesOf(sel)
  if (cls.length) return cls.every((c) => used.has(c))
  return base
}
/* One selector, scoped. */
function scope(sel) {
  const m = /^(:root|html|body)(?![\w-])(.*)$/.exec(sel)
  if (m) return [`${SCOPE}${m[2]}`]
  // The first compound selector: up to the first combinator outside brackets.
  let depth = 0
  let end = sel.length
  for (let k = 0; k < sel.length; k++) {
    const ch = sel[k]
    if (ch === '(' || ch === '[') depth++
    if (ch === ')' || ch === ']') depth--
    if (depth === 0 && /[\s>+~]/.test(ch)) {
      end = k
      break
    }
  }
  const first = sel.slice(0, end)
  const rest = sel.slice(end)
  const out = [`${SCOPE} ${sel}`]
  if (ROOTS.some((r) => new RegExp(`\\.${r}(?![\\w-])`).test(first))) {
    const pseudo = first.search(/:(?![^(]*\))/)
    const at = pseudo === -1 ? first.length : pseudo
    out.push(`${first.slice(0, at)}${SCOPE}${first.slice(at)}${rest}`)
  }
  return out
}

const animations = new Set()
/* LAS's page-level rules (html, body, :root) land on the forms' roots themselves (the dialog backdrop, the
   pick list, the tooltip): only their variables and type are kept there, never the page's background,
   margins or sizes. */
const PAGE_LEVEL = /^(:root|html|body)(?![\w-])/
const pageSafe = (body) =>
  body
    .split(';')
    .map((d) => d.trim())
    .filter((d) => d && (d.startsWith('--') || /^(font|line-height|color|-webkit-font-smoothing|text-rendering|font-synthesis|color-scheme)\b/.test(d)))
    .join(';\n') + ';'
function emit(nodes, base) {
  let out = ''
  for (const n of nodes) {
    if (n.type === 'rule') {
      const kept = splitList(n.selector).filter((s) => keep(s, base))
      if (!kept.length) continue
      for (const [, name] of n.body.matchAll(/animation(?:-name)?\s*:\s*([\w-]+)/g)) animations.add(name)
      const body = kept.every((s) => PAGE_LEVEL.test(s)) ? pageSafe(n.body) : n.body
      if (body === ';') continue
      out += `${kept.flatMap(scope).join(',\n')} {\n  ${body.replace(/\s*\n\s*/g, '\n  ')}\n}\n`
    } else if (n.children) {
      const inner = emit(n.children, base)
      if (inner) out += `${n.prelude} {\n${inner}}\n`
    }
  }
  return out
}
const keyframes = new Map()
let css = ''
for (const file of ORDER) {
  let text
  try {
    text = readFileSync(path.join(styles, file), 'utf8')
  } catch {
    continue
  }
  const nodes = parse(text)
  for (const n of nodes) if (n.type === 'at' && /^@(-webkit-)?keyframes\s/.test(n.prelude)) keyframes.set(n.prelude.split(/\s+/)[1], `${n.prelude} {${n.body}}\n`)
  const part = emit(nodes, BASE.has(file))
  if (part) css += `\n/* ---- from LAS src/styles/${file} ---- */\n${part}`
}
const frames = [...animations].filter((a) => keyframes.has(a)).map((a) => keyframes.get(a)).join('')
const header = `/*\n * GENERATED by scripts/las-forms-css.mjs from Loans-Against-Securities/src/styles: do not edit by hand.\n * LAS's own styles for its New loan application and New drawdown forms (src/las), scoped to .las-scope.\n */\n`
writeFileSync(path.join(portal, 'src', 'las', 'las-forms.css'), header + frames + css)
console.log(`las-forms.css: ${(header + frames + css).length} chars, ${used.size} class names, ${animations.size} animations`)
