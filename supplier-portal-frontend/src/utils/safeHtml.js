import { Fragment, createElement } from 'react'

// Shows an email's HTML content safely (components/common/SafeHtml.jsx). The backend has already sanitised it (safe_html.py, a strict allowlist); as defence
// in depth it is never put in the page as HTML here either (no dangerouslySetInnerHTML): it is parsed into an inert
// document (DOMParser runs no scripts and loads nothing) and rebuilt as React elements from the same allowlist, so only
// these tags, an <a>'s http(s) / mailto href and a cell's colspan / rowspan can ever reach the DOM. Everything else is
// dropped (script, style, iframe... with their content), and text is always text.
const ALLOWED = new Set(['p', 'br', 'b', 'strong', 'i', 'em', 'u', 'ul', 'ol', 'li', 'table', 'thead', 'tbody', 'tr', 'th', 'td', 'a', 'span', 'div', 'h1', 'h2', 'h3', 'h4'])
const DROP = new Set(['script', 'style', 'iframe', 'frame', 'frameset', 'object', 'embed', 'applet', 'noscript', 'noembed', 'noframes', 'template', 'svg', 'math', 'head', 'title', 'textarea', 'select', 'option', 'xmp', 'plaintext', 'canvas', 'audio', 'video'])
// Elements whose text children React (and HTML) do not allow.
const NO_TEXT = new Set(['table', 'thead', 'tbody', 'tr', 'ul', 'ol'])
// eslint-disable-next-line no-control-regex
const INVISIBLE = /[\u0000-\u0020\u007f-\u009f\u200b-\u200f\u2028\u2029\ufeff]/

export function safeHref(value) {
  const href = String(value ?? '').trim()
  if (!href || INVISIBLE.test(href)) return null
  return /^(https?:\/\/|mailto:)/i.test(href) ? href : null
}

function convert(node, key, parentTag) {
  if (node.nodeType === 3) return NO_TEXT.has(parentTag) ? null : node.nodeValue
  if (node.nodeType !== 1) return null // comments, processing instructions
  const tag = node.nodeName.toLowerCase()
  if (DROP.has(tag)) return null
  const children = Array.from(node.childNodes, (child, i) => convert(child, i, ALLOWED.has(tag) ? tag : parentTag)).filter((c) => c !== null && c !== '')
  if (!ALLOWED.has(tag)) return children.length ? createElement(Fragment, { key }, ...children) : null
  const props = { key }
  if (tag === 'a') {
    const href = safeHref(node.getAttribute('href'))
    if (href) Object.assign(props, { href, target: '_blank', rel: 'noopener noreferrer nofollow' })
  }
  if (tag === 'td' || tag === 'th') {
    for (const [attr, prop] of [['colspan', 'colSpan'], ['rowspan', 'rowSpan']]) {
      const value = node.getAttribute(attr)
      if (value && /^\d{1,3}$/.test(value)) props[prop] = Number(value)
    }
  }
  if (tag === 'br') return createElement('br', props)
  return createElement(tag, props, ...children)
}

export function toSafeElements(html) {
  if (!html || typeof DOMParser === 'undefined') return null
  const doc = new DOMParser().parseFromString(String(html), 'text/html')
  return Array.from(doc.body.childNodes, (node, i) => convert(node, i, 'body')).filter((c) => c !== null && c !== '')
}
