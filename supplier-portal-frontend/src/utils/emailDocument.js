import { safeHref } from './safeHtml'

// A self-contained HTML email (a whole page with its own <style>) is shown as itself, in a frame of its own, not rebuilt
// in the portal's styling (components/common/EmailFrame.jsx). It is untrusted markup, so it gets three locks:
//   1. the frame is sandboxed: no scripts, no forms, no access to the portal's page, cookies or storage;
//   2. a content policy inside it: no scripts, no network but https images and fonts, no forms, no frames, no <base>;
//   3. this scrub, which drops active elements and attributes before the page is even handed to the frame.
// DOMParser builds an inert document (it runs no scripts and loads nothing), so the scrub never executes the email.

const REMOVE = 'script, noscript, template, iframe, frame, frameset, object, embed, applet, base, form, meta, link, portal, dialog'
// Attributes that can point somewhere: kept only when they are plain http(s), mailto or an inline image.
const URL_ATTRS = ['href', 'src', 'srcset', 'action', 'formaction', 'background', 'poster', 'xlink:href', 'data']

export const EMAIL_POLICY = "default-src 'none'; img-src https: data:; style-src 'unsafe-inline'; font-src https: data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"

const okUrl = (value) => Boolean(safeHref(value)) || /^data:image\/(png|jpe?g|gif|webp);base64,[a-z0-9+/=\s]+$/i.test(String(value).trim())

// The email as the frame's own document: scrubbed, with the content policy first and links opening in a new tab.
export function emailSrcDoc(html) {
  const doc = new DOMParser().parseFromString(String(html ?? ''), 'text/html')
  doc.querySelectorAll(REMOVE).forEach((node) => node.remove())
  for (const el of doc.querySelectorAll('*')) {
    for (const attr of Array.from(el.attributes)) {
      const name = attr.name.toLowerCase()
      if (name.startsWith('on')) el.removeAttribute(attr.name)
      else if (URL_ATTRS.includes(name) && !okUrl(attr.value)) el.removeAttribute(attr.name)
    }
    if (el.tagName === 'A') {
      el.setAttribute('target', '_blank')
      el.setAttribute('rel', 'noopener noreferrer')
    }
  }
  const head = doc.head || doc.documentElement.insertBefore(doc.createElement('head'), doc.body)
  const policy = doc.createElement('meta')
  policy.setAttribute('http-equiv', 'Content-Security-Policy')
  policy.setAttribute('content', EMAIL_POLICY)
  // The email's own colours stay as it set them; only the viewer's dark scheme is kept out of the page.
  const base = doc.createElement('style')
  base.textContent = 'html{color-scheme:only light}body{margin:0}'
  head.prepend(base)
  head.prepend(policy)
  return `<!doctype html>${doc.documentElement.outerHTML}`
}
