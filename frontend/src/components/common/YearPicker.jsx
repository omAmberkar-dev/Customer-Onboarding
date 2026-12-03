import FieldTip from './FieldTip'
import { useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { CalendarDays, ChevronLeft, ChevronRight } from 'lucide-react'
import FlagNote from './FlagNote'
import { flagClass, useFlag, useLocked } from '../../context/flags-context'

export const MIN_YEAR = 1800
const PER_PAGE = 12 // 4 columns x 3 rows
const COLUMNS = 4
const POPOVER_WIDTH = 248
const POPOVER_HEIGHT = 214

const thisYear = () => new Date().getFullYear()
// The year held in the form, or 0 when it holds nothing usable (blank, or something a draft or an older record put there: "0000", "1700").
const yearOf = (value) => {
  const year = /^\d{4}$/.test(String(value ?? '').trim()) ? Number(value) : 0
  return year >= MIN_YEAR && year <= thisYear() ? year : 0
}
// The page of twelve years a year is on. Pages end at the current year, so the first one shows the latest years.
const pageStartOf = (year, last = thisYear()) => last - (PER_PAGE - 1) - PER_PAGE * Math.floor((last - year) / PER_PAGE)

// A year-only picker for the form: a button that opens a grid of years, twelve to a page, newest first, with arrows to older and newer
// pages. The year cannot be typed, so it is always a real one (not before MIN_YEAR, not in the future). Blank until one is chosen.
// Plugs into react-hook-form as SelectMenu does (`register` for the value, `watch` / `setValue` to read and set it), and is drawn in a
// portal so a scrolling form never clips it. Keyboard: arrows move over the years, PageUp / PageDown change page, Enter chooses, Esc closes.
export default function YearPicker({ tooltip, label, name, register, watch, setValue, error, required, locked: lockedProp = false, placeholder = 'Select year', className = '' }) {
  const [open, setOpen] = useState(false)
  const [placement, setPlacement] = useState(null)
  const [active, setActive] = useState(thisYear())
  const triggerRef = useRef(null)
  const popoverRef = useRef(null)
  const gridId = useId()
  const errorId = error ? `${name}-error` : undefined
  const flag = useFlag(name)
  const locked = useLocked(name, lockedProp)

  const selected = yearOf(watch(name))
  const last = thisYear()
  const pageStart = pageStartOf(active, last)

  const openGrid = () => {
    const rect = triggerRef.current.getBoundingClientRect()
    const flip = window.innerHeight - rect.bottom - 12 < POPOVER_HEIGHT && rect.top - 12 > window.innerHeight - rect.bottom - 12
    setPlacement({
      left: Math.max(8, Math.min(rect.left, window.innerWidth - POPOVER_WIDTH - 8)),
      ...(flip ? { bottom: window.innerHeight - rect.top + 4 } : { top: rect.bottom + 4 }),
    })
    setActive(selected || last)
    setOpen(true)
  }

  const close = (returnFocus = false) => {
    setOpen(false)
    if (returnFocus) triggerRef.current?.focus()
  }

  const choose = (year) => {
    if (year < MIN_YEAR || year > last) return
    setValue(name, String(year), { shouldDirty: true, shouldTouch: true, shouldValidate: true })
    close(true)
  }

  const move = (delta) => setActive((year) => Math.min(last, Math.max(MIN_YEAR, year + delta)))

  useEffect(() => {
    if (!open) return undefined
    const onPointerDown = (event) => {
      if (!popoverRef.current?.contains(event.target) && !triggerRef.current?.contains(event.target)) close()
    }
    const onScroll = (event) => { if (!popoverRef.current?.contains(event.target)) close() }
    document.addEventListener('mousedown', onPointerDown)
    window.addEventListener('scroll', onScroll, true)
    window.addEventListener('resize', close)
    return () => {
      document.removeEventListener('mousedown', onPointerDown)
      window.removeEventListener('scroll', onScroll, true)
      window.removeEventListener('resize', close)
    }
  }, [open])

  // The grid has the focus while it is open, so the arrow keys work at once.
  useEffect(() => {
    if (open) popoverRef.current?.querySelector('[role="grid"]')?.focus()
  }, [open])

  const onTriggerKeyDown = (event) => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      if (!open && !locked) openGrid()
    }
  }

  const onGridKeyDown = (event) => {
    const steps = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -COLUMNS, ArrowDown: COLUMNS, PageUp: -PER_PAGE, PageDown: PER_PAGE }
    if (event.key in steps) {
      event.preventDefault()
      move(steps[event.key])
    } else if (event.key === 'Home') {
      event.preventDefault()
      setActive(pageStart)
    } else if (event.key === 'End') {
      event.preventDefault()
      setActive(Math.min(last, pageStart + PER_PAGE - 1))
    } else if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      choose(active)
    } else if (event.key === 'Escape') {
      // Keep Escape for this grid; an enclosing popup would otherwise close as well.
      event.preventDefault()
      event.stopPropagation()
      close(true)
    } else if (event.key === 'Tab') {
      close()
    }
  }

  // Newest first: the page's years run from its latest down, a row of four at a time.
  const years = Array.from({ length: PER_PAGE }, (_, index) => pageStart + PER_PAGE - 1 - index)
  const olderPage = pageStart > MIN_YEAR
  const newerPage = pageStart + PER_PAGE - 1 < last

  return (
    <div className={`relative ${className}`}>
      <label className="mb-1.5 block text-[13px] font-semibold text-navy-900" htmlFor={name}>
        {label}{required && <span className="ml-1 text-red-600" aria-hidden="true">*</span>}
      </label>
      <FieldTip name={name} tooltip={tooltip} />
      <input type="hidden" {...register(name)} />
      <button
        ref={triggerRef}
        type="button"
        id={name}
        aria-haspopup="grid"
        aria-expanded={open}
        aria-controls={open ? gridId : undefined}
        aria-invalid={Boolean(error)}
        aria-required={required}
        aria-readonly={locked || undefined}
        aria-describedby={errorId}
        tabIndex={locked ? -1 : undefined}
        onClick={() => (open ? close() : !locked && openGrid())}
        onKeyDown={onTriggerKeyDown}
        className={`app-field flex items-center justify-between gap-2 text-left ${locked ? 'app-field--locked' : ''} ${flagClass(flag)}`}
      >
        <span className={`truncate tabular-nums ${selected ? '' : 'text-[#8a94a6]'}`}>{selected || placeholder}</span>
        <CalendarDays size={16} className="shrink-0 text-slate-500" aria-hidden="true" />
      </button>

      {open && placement && createPortal(
        <div
          ref={popoverRef}
          style={{ position: 'fixed', zIndex: 100, width: POPOVER_WIDTH, left: placement.left, top: placement.top, bottom: placement.bottom }}
          className="motion-pop overflow-hidden rounded-xl border border-slate-200 bg-white shadow-[0_12px_32px_rgba(16,42,76,0.18)]"
        >
          <div className="flex items-center justify-between gap-2 border-b border-slate-100 px-2 py-1.5">
            <button type="button" onClick={() => setActive(pageStart - 1)} disabled={!olderPage} aria-label="Earlier years" className="grid size-8 place-items-center rounded-lg text-slate-600 transition hover:bg-brand-50 disabled:cursor-not-allowed disabled:opacity-30 disabled:hover:bg-transparent">
              <ChevronLeft size={16} aria-hidden="true" />
            </button>
            <span className="text-[13px] font-bold tabular-nums text-navy-900" aria-live="polite">{pageStart} – {Math.min(last, pageStart + PER_PAGE - 1)}</span>
            <button type="button" onClick={() => setActive(Math.min(last, pageStart + PER_PAGE))} disabled={!newerPage} aria-label="Later years" className="grid size-8 place-items-center rounded-lg text-slate-600 transition hover:bg-brand-50 disabled:cursor-not-allowed disabled:opacity-30 disabled:hover:bg-transparent">
              <ChevronRight size={16} aria-hidden="true" />
            </button>
          </div>
          <div id={gridId} role="grid" tabIndex={0} aria-label={`${label}: choose a year`} aria-activedescendant={`${gridId}-${active}`} onKeyDown={onGridKeyDown} className="grid grid-cols-4 gap-1 p-2 outline-none">
            {years.map((year) => {
              const future = year > last
              const isSelected = year === selected
              return (
                <button
                  key={year}
                  id={`${gridId}-${year}`}
                  type="button"
                  role="gridcell"
                  tabIndex={-1}
                  disabled={future}
                  aria-selected={isSelected}
                  onMouseDown={(event) => event.preventDefault()}
                  onMouseEnter={() => setActive(year)}
                  onClick={() => choose(year)}
                  className={`h-9 rounded-lg text-[13px] tabular-nums transition ${isSelected ? 'bg-brand-600 font-bold text-white' : year === active ? 'bg-brand-50 font-semibold text-brand-700' : 'text-navy-900 hover:bg-brand-50'} ${future ? 'cursor-not-allowed opacity-30' : ''}`}
                >
                  {year}
                </button>
              )
            })}
          </div>
        </div>,
        document.body,
      )}
      {error && <p id={errorId} className="mt-1 text-[11px] font-medium text-red-600">{error.message}</p>}
      <FlagNote name={name} />
    </div>
  )
}
