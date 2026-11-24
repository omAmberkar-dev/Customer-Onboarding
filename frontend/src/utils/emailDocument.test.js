// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { EMAIL_POLICY, emailSrcDoc } from './emailDocument'

const PAGE = '<!doctype html><html><head><title>Memo</title><style>td{border:1px solid #ccc}</style></head><body><table><tr><td>Sanction No.</td><td>100134</td></tr></table></body></html>'

describe('emailSrcDoc', () => {
  it('keeps the email’s own markup and styling', () => {
    const out = emailSrcDoc(PAGE)
    expect(out.startsWith('<!doctype html>')).toBe(true)
    expect(out).toContain('td{border:1px solid #ccc}')
    expect(out).toContain('<td>100134</td>')
  })

  it('puts the content policy first, ahead of anything the email brought', () => {
    const doc = new DOMParser().parseFromString(emailSrcDoc(PAGE), 'text/html')
    const first = doc.head.firstElementChild
    expect(first.getAttribute('http-equiv')).toBe('Content-Security-Policy')
    expect(first.getAttribute('content')).toBe(EMAIL_POLICY)
    expect(EMAIL_POLICY).toContain("default-src 'none'")
  })

  it('drops scripts, frames, forms, base, meta refresh and event handlers', () => {
    const hostile = '<html><head><meta http-equiv="refresh" content="0;url=https://evil.test"><base href="https://evil.test/"><script>alert(1)</script></head>'
      + '<body onload="alert(2)"><iframe src="https://evil.test"></iframe><form action="https://evil.test"><input></form>'
      + '<p onclick="alert(3)">Hello</p><object data="x"></object></body></html>'
    const out = emailSrcDoc(hostile)
    for (const bad of ['<script', 'alert(', 'evil.test', '<iframe', '<form', '<object', 'onload', 'onclick', 'http-equiv="refresh"']) expect(out).not.toContain(bad)
    expect(out).toContain('Hello')
  })

  it('keeps https and mailto links (opening in a new tab) and drops javascript: ones', () => {
    const out = emailSrcDoc('<html><body><a href="https://las.test/s/1">ok</a><a href="javascript:alert(1)">bad</a><a href="mailto:a@x.test">mail</a></body></html>')
    const doc = new DOMParser().parseFromString(out, 'text/html')
    const links = Array.from(doc.querySelectorAll('a'))
    expect(links[0].getAttribute('href')).toBe('https://las.test/s/1')
    expect(links[0].getAttribute('target')).toBe('_blank')
    expect(links[0].getAttribute('rel')).toBe('noopener noreferrer')
    expect(links[1].hasAttribute('href')).toBe(false)
    expect(links[2].getAttribute('href')).toBe('mailto:a@x.test')
  })

  it('keeps https and inline images but not other schemes', () => {
    const out = emailSrcDoc('<html><body><img src="https://las.test/logo.png"><img src="data:image/png;base64,iVBORw0KGgo="><img src="data:text/html;base64,PHNjcmlwdD4="><img src="file:///c:/x.png"></body></html>')
    const doc = new DOMParser().parseFromString(out, 'text/html')
    const imgs = Array.from(doc.querySelectorAll('img'))
    expect(imgs[0].getAttribute('src')).toBe('https://las.test/logo.png')
    expect(imgs[1].getAttribute('src')).toMatch(/^data:image\/png/)
    expect(imgs[2].hasAttribute('src')).toBe(false)
    expect(imgs[3].hasAttribute('src')).toBe(false)
  })
})
