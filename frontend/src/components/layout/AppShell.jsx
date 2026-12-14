import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { ArrowLeft, Bell, ChevronDown, ChevronRight, Files, Landmark, LogOut, Menu, UserCog, Wallet, X } from 'lucide-react'
import AppLogo from '../common/AppLogo'
import { Illustration } from '../common/Illustration'
import FourthSignalMark from '../common/FourthSignalMark'
import useAuth from '../../hooks/useAuth'
import VendorProfilePanel from './VendorProfilePanel'
import NotificationBell from './NotificationBell'
import ThemeToggle from './ThemeToggle'
import { NOTIFICATION_UNREAD_EVENT } from '../../utils/liveEvents'
import { NAV_ITEMS, isActivePath, pageFor } from './navigation'
import { OPEN_PROFILE_EVENT } from '../../utils/events'
import { STAGES, WAITING_STAGES, homeForStage } from '../../utils/stages'
import { displayName } from '../../utils/customer'

/*
 * The signed-in frame in DSA Central's design (DSA-APP-schema src/app-shell.jsx; human, 2026-11-19): a slim icon rail
 * with the brand at its top that opens on hover or keyboard focus (a drawer on phones), a top bar with the working
 * breadcrumb, the notifications and the account menu, then the page header (eyebrow, title, description and the page's
 * actions) over the page. Styles: styles/shell.css.
 */

// The sidebar is always the icon rail: it opens over the page only while it is hovered or focused, and folds again when the pointer
// leaves (the page never shifts; styles/shell.css).
function useRail() {
  return 'collapsed'
}

// The avatar's initials.
const initials = (name) => name.split(/[\s@._-]+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('') || 'C'

// The brand mark: the Fourth Signal mark (the same artwork as the browser tab icon) in a white tile.
function BrandMark() {
  return (
    <span className="shell-brand__mark" aria-hidden="true">
      <FourthSignalMark />
    </span>
  )
}

// The avatar and name; the menu says who is signed in, then Your details and Sign out. Arrow keys move through it,
// Escape closes it and returns the focus to the button.
function AccountMenu({ name, canViewProfile, onProfile, onSignOut }) {
  const [open, setOpen] = useState(false)
  const root = useRef(null)
  const menu = useRef(null)
  const trigger = useRef(null)
  const close = (returnFocus = false) => {
    setOpen(false)
    if (returnFocus) trigger.current?.focus()
  }
  useEffect(() => {
    if (!open) return undefined
    const down = (e) => { if (!root.current?.contains(e.target)) setOpen(false) }
    document.addEventListener('mousedown', down)
    menu.current?.querySelector('[role="menuitem"]')?.focus()
    return () => document.removeEventListener('mousedown', down)
  }, [open])
  const onKeyDown = (e) => {
    const items = [...(menu.current?.querySelectorAll('[role="menuitem"]') || [])]
    if (e.key === 'Escape') { e.preventDefault(); close(true) }
    else if (e.key === 'Tab') close()
    else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      const at = items.indexOf(document.activeElement)
      items[(at + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length]?.focus()
    }
  }
  const choose = (action) => () => { close(true); action() }
  return (
    <div className="shell-account" ref={root}>
      <button ref={trigger} type="button" className="shell-account__button" aria-haspopup="menu" aria-expanded={open} aria-label={`Account Menu for ${name}`} onClick={() => setOpen((v) => !v)}>
        <span className="shell-avatar" aria-hidden="true">{initials(name)}</span>
        <span className="shell-account__name">{name}</span>
        <ChevronDown className="shell-account__chevron" aria-hidden="true" />
      </button>
      {open && (
        <div ref={menu} className="shell-menu" role="menu" aria-label="Account" onKeyDown={onKeyDown}>
          <div className="shell-menu__who">
            <span className="shell-avatar shell-avatar--large" aria-hidden="true">{initials(name)}</span>
            <span><b>{name}</b><small>Customer</small></span>
          </div>
          {canViewProfile && <button type="button" role="menuitem" onClick={choose(onProfile)}><UserCog aria-hidden="true" /> Your details</button>}
          <hr />
          <button type="button" role="menuitem" className="is-danger" onClick={choose(onSignOut)}><LogOut aria-hidden="true" /> Sign out</button>
        </div>
      )}
    </div>
  )
}

// Workspace › Page. Every crumb but the last is a link.
function Breadcrumbs({ page, homePath, linkHome }) {
  return (
    <nav className="shell-crumbs" aria-label="Breadcrumb">
      <ol>
        <li>{linkHome ? <Link to={homePath}>Workspace</Link> : <span>Workspace</span>}</li>
        <li className="is-current"><ChevronRight className="shell-crumbs__sep" aria-hidden="true" /><span aria-current="page" title={page}>{page}</span></li>
      </ol>
    </nav>
  )
}

// One rail entry: a link, or (Profile) a button that opens the profile panel. The label fades in as the rail opens.
function NavEntry({ item, pathname, onProfile }) {
  const Icon = item.icon
  const active = isActivePath(item, pathname)
  const body = <><span className="shell-nav__icon"><Icon aria-hidden="true" /></span><span className="shell-nav__label">{item.label}</span></>
  if (item.profile) return <button type="button" onClick={onProfile} title={item.label}>{body}</button>
  return <Link to={item.to} aria-current={active ? 'page' : undefined} title={item.label}>{body}</Link>
}

// LAS's sidebar: the pages grouped under dropdown headers (Lending, Servicing, Records), each header opens or closes its pages. The group
// comes from each page's `eyebrow`; the Dashboard has none and stays on its own. Every group starts open.
const SECTION_ICONS = { Lending: Landmark, Servicing: Wallet, Records: Files }
function NavSections({ items, pathname, onProfile }) {
  // Every group starts closed: only the group headers show. A group the customer opened stays as they left it; a group holding the
  // page they are on opens by itself, so the current page is never hidden.
  const [opened, setOpened] = useState({})
  const blocks = []
  for (const item of items) {
    if (!(item.eyebrow in SECTION_ICONS)) { blocks.push({ item }); continue }
    const last = blocks[blocks.length - 1]
    if (last?.name === item.eyebrow) last.items.push(item)
    else blocks.push({ name: item.eyebrow, items: [item] })
  }
  return blocks.map((b) => {
    if (!b.name) return <NavEntry key={b.item.label} item={b.item} pathname={pathname} onProfile={onProfile} />
    const Icon = SECTION_ICONS[b.name]
    const holdsPage = b.items.some((item) => isActivePath(item, pathname))
    const isOpen = b.name in opened ? opened[b.name] : holdsPage
    const isClosed = !isOpen
    return (
      <div key={b.name} className={`shell-nav__section${isClosed ? ' is-closed' : ''}`}>
        <button type="button" className="shell-nav__head" aria-expanded={isOpen}
          onClick={() => setOpened((o) => ({ ...o, [b.name]: !isOpen }))}>
          <span className="shell-nav__icon"><Icon aria-hidden="true" /></span>
          <span className="shell-nav__label">{b.name}</span>
          <ChevronDown className="shell-nav__chev" aria-hidden="true" />
        </button>
        {!isClosed && (
          <div className="shell-nav__items">
            {b.items.map((item) => <NavEntry key={item.label} item={item} pathname={pathname} onProfile={onProfile} />)}
          </div>
        )}
      </div>
    )
  })
}

// The Notification Center in the left navigation drawer, for a phone (2026-11-23): the header's notifications icon is not shown below 768 px, so
// the drawer opens the page instead, with the unread count the icon works out. Not shown on a desktop (shell.css .shell-nav__mobile-only).
function MobileNotificationEntry({ pathname }) {
  const [count, setCount] = useState(0)
  useEffect(() => {
    const on = (e) => setCount(Number(e.detail?.count) || 0)
    window.addEventListener(NOTIFICATION_UNREAD_EVENT, on)
    return () => window.removeEventListener(NOTIFICATION_UNREAD_EVENT, on)
  }, [])
  const here = pathname === '/notifications'
  return (
    <Link to="/notifications" className="shell-nav__mobile-only" aria-current={here ? 'page' : undefined} title="Notification Center" aria-label={count ? `Notification Center: ${count} unread` : 'Notification Center'}>
      <span className="shell-nav__icon"><Bell aria-hidden="true" /></span>
      <span className="shell-nav__label">Notification Center</span>
      {count > 0 && <b className="shell-nav__badge" aria-hidden="true">{count > 99 ? '99+' : count}</b>}
    </Link>
  )
}

// The page header: the eyebrow, the title and the description, with the page's actions at the right.
// LAS's page header as a card: the page's icon in a blue tile, the eyebrow, title and description, the actions, and the page's picture at the right.
function PageHeader({ eyebrow, title, description, actions, icon: Icon, art }) {
  return (
    <header className="shell-page-title">
      {Icon && <span className="shell-page-icon" aria-hidden="true"><Icon /></span>}
      <div className="shell-page-text min-w-0">
        {eyebrow && <span className="shell-eyebrow">{eyebrow}</span>}
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </div>
      {actions && <div className="shell-page-actions no-print">{actions}</div>}
      {art && <div className="shell-page-art no-print" aria-hidden="true"><Illustration name={art} size={84} /></div>}
    </header>
  )
}

// `breadcrumb` names the page; `title` (the breadcrumb when not given), `eyebrow`, `description` and `actions` fill its
// header (eyebrow and description default to the page's own, navigation.js). A page with a header of its own
// (`heading={false}`: the application status, agreement signing) keeps only the breadcrumb in the top bar.
export default function AppShell({ breadcrumb, title, eyebrow, description, actions, heading = true, children, backTo, onBack }) {
  const { logout, user, profile, stage, updateProfile } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [profileOpen, setProfileOpen] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const rail = useRail()
  // Every section beyond following the application exists only once the customer is active.
  const isActive = stage === STAGES.active
  // While the application is being reviewed the customer can still look at what they submitted, but not change it.
  const canViewProfile = isActive || WAITING_STAGES.includes(stage)
  const showSidebar = isActive && !backTo
  const homePath = homeForStage(stage)
  const name = displayName(profile, user)
  const openProfile = () => { if (canViewProfile) { setMenuOpen(false); setProfileOpen(true) } }
  const page = pageFor(location.pathname)

  // Pages (and the header search) ask for the profile to open with this event.
  useEffect(() => {
    if (!canViewProfile) return undefined
    const open = () => setProfileOpen(true)
    window.addEventListener(OPEN_PROFILE_EVENT, open)
    return () => window.removeEventListener(OPEN_PROFILE_EVENT, open)
  }, [canViewProfile])

  // The phone drawer: a modal panel. While open it takes focus (its first link), keeps Tab inside itself, locks the
  // page behind it from scrolling, closes on Escape, on a tap of the scrim or a swipe left, and on a page change, and
  // hands focus back to its menu button. Growing past the phone width closes it.
  const menuToggleRef = useRef(null)
  const drawerRef = useRef(null)
  const swipeStart = useRef(null)
  const closeMenu = () => { setMenuOpen(false); menuToggleRef.current?.focus() }
  useEffect(() => { setMenuOpen(false) }, [location.pathname])
  useEffect(() => {
    if (!menuOpen) return undefined
    const drawer = drawerRef.current
    const focusable = () => [...(drawer?.querySelectorAll('a[href], button:not([disabled])') || [])]
    focusable()[0]?.focus()
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const onKey = (e) => {
      if (e.key === 'Escape') { e.preventDefault(); closeMenu(); return }
      if (e.key !== 'Tab') return
      const items = focusable()
      if (!items.length) return
      const first = items[0]
      const last = items[items.length - 1]
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus() }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus() }
    }
    const phone = window.matchMedia('(max-width: 768px)')
    const onWiden = () => { if (!phone.matches) setMenuOpen(false) }
    document.addEventListener('keydown', onKey)
    phone.addEventListener('change', onWiden)
    return () => {
      document.body.style.overflow = previousOverflow
      document.removeEventListener('keydown', onKey)
      phone.removeEventListener('change', onWiden)
    }
  }, [menuOpen])
  const onDrawerTouchStart = (e) => { swipeStart.current = e.touches[0].clientX }
  const onDrawerTouchEnd = (e) => {
    const start = swipeStart.current
    swipeStart.current = null
    if (start !== null && start - e.changedTouches[0].clientX > 60) closeMenu()
  }

  const handleSignOut = () => {
    logout()
    navigate('/', { replace: true })
  }

  return (
    <div className="app-shell shell-app relative overflow-x-clip" data-rail={rail}>
      {showSidebar && (
        <>
          <aside
            id="shell-sidebar"
            ref={drawerRef}
            className={`shell-sidebar no-print${menuOpen ? ' is-open' : ''}`}
            aria-label="Sections"
            role={menuOpen ? 'dialog' : undefined}
            aria-modal={menuOpen ? 'true' : undefined}
            onTouchStart={onDrawerTouchStart}
            onTouchEnd={onDrawerTouchEnd}
          >
            <div className="shell-sidebar__panel">
              <Link to={homePath} className="shell-brand" aria-label="Customer Self Service Portal Home">
                <BrandMark />
                <span className="shell-brand__text"><strong>Customer Self Service Portal</strong><small>Loans Against Securities</small></span>
              </Link>
              <p className="shell-sidebar__heading">Workspace</p>
              <nav className="shell-nav" aria-label="Portal navigation">
                {user && isActive && <MobileNotificationEntry pathname={location.pathname} />}
                <NavSections items={NAV_ITEMS.filter((i) => i.group !== 'account')} pathname={location.pathname} onProfile={openProfile} />
                <hr className="shell-nav__rule" />
                {NAV_ITEMS.filter((i) => i.group === 'account').map((item) => <NavEntry key={item.label} item={item} pathname={location.pathname} onProfile={openProfile} />)}
              </nav>
            </div>
          </aside>
          {menuOpen && <div className="shell-scrim" onClick={closeMenu} aria-hidden="true" />}
        </>
      )}

      <div className={`shell-main transition-[padding] duration-200 ${profileOpen && !isActive ? 'lg:pr-[42rem]' : ''}`}>
        {!backTo && (
          <header className="shell-topbar no-print">
            <div className="shell-topbar__left">
              {showSidebar && (
                <button ref={menuToggleRef} type="button" className="shell-icon-button shell-menu-toggle" aria-label="Toggle navigation" aria-expanded={menuOpen} aria-controls="shell-sidebar" onClick={() => (menuOpen ? closeMenu() : setMenuOpen(true))}>
                  {menuOpen ? <X aria-hidden="true" /> : <Menu aria-hidden="true" />}
                </button>
              )}
              {/* Before the customer is active there is no rail, so the brand sits in the top bar. */}
              {!showSidebar && <AppLogo compact to={homePath} subtitle="Your loans, in one place" />}
              {breadcrumb && <Breadcrumbs page={breadcrumb} homePath={homePath} linkHome={isActive} />}
            </div>
            <div className="shell-topbar__right">
              {/* The day / night switch sits next to the notifications icon (moved from the top left, 2026-11-30). */}
              <ThemeToggle />
              {/* The ONE notifications icon only exists once onboarding is complete; below 768 px the Notification Center is in the left drawer. */}
              {user && isActive && <NotificationBell />}
              <AccountMenu name={name} canViewProfile={canViewProfile} onProfile={openProfile} onSignOut={handleSignOut} />
            </div>
          </header>
        )}


        <main className={`app-shell__main shell-content relative flex min-w-0 flex-1 flex-col ${backTo ? 'guest-shell__main min-h-0 p-2' : ''}`}>
          {backTo && (
            <div className="no-print mx-auto mb-1 w-full shrink-0 px-3">
              {onBack ? (
                // The page needs to confirm first (e.g. unsaved progress would be lost), so it decides when to leave.
                <button type="button" onClick={onBack} className="inline-flex min-h-8 items-center gap-2 rounded-lg px-2 text-sm font-bold text-slate-600 transition hover:bg-white hover:text-navy-900">
                  <ArrowLeft size={18} /> Back
                </button>
              ) : (
                <Link to={backTo} className="inline-flex min-h-8 items-center gap-2 rounded-lg px-2 text-sm font-bold text-slate-600 transition hover:bg-white hover:text-navy-900">
                  <ArrowLeft size={18} /> Back
                </Link>
              )}
            </div>
          )}
          {!backTo && breadcrumb && heading && (
            <div className="mx-auto w-full max-w-[1920px] shrink-0 px-3 sm:px-3.5">
              <PageHeader eyebrow={eyebrow ?? page?.eyebrow} title={title || breadcrumb} description={description ?? page?.description} actions={actions} icon={page?.icon} art={page?.art} />
            </div>
          )}
          {children}
        </main>
      </div>
      <VendorProfilePanel open={profileOpen} onClose={() => setProfileOpen(false)} profile={profile} onProfileRefresh={updateProfile} readOnly={!isActive} />
    </div>
  )
}
