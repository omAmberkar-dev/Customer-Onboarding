// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { DataTable } from './FinanceUi'

// Below 640px a table's rows are shown as cards, and only the cards: never both layouts at once.
const setPhone = (phone) => {
  window.matchMedia = (query) => ({ matches: phone && query === '(max-width: 639px)', media: query, addEventListener: () => {}, removeEventListener: () => {} })
}

const rows = [
  { id: 'r1', date: '2026-11-02', ref: 'RCPT-1', amount: 1500, status: 'Settled' },
  { id: 'r2', date: '2026-11-09', ref: 'RCPT-2', amount: 9000, status: 'Pending' },
]
const columns = [
  { key: 'ref', label: 'Receipt No.', render: (r) => <b>{r.ref}</b> },
  { key: 'date', label: 'Date' },
  { key: 'amount', label: 'Amount', align: 'right', render: (r) => `₹${r.amount}` },
  { key: 'status', label: 'Status', render: (r) => <span data-testid="badge">{r.status}</span> },
]

afterEach(() => { cleanup(); delete window.matchMedia })

describe('DataTable on a phone', () => {
  it('shows each row as one labelled card and no table', () => {
    setPhone(true)
    render(<DataTable columns={columns} rows={rows} caption="Payment history" initialSort={{ key: 'date', dir: 'asc' }} />)
    expect(screen.queryByRole('table')).toBeNull()
    const cards = within(screen.getByRole('list', { name: 'Payment history' })).getAllByRole('listitem')
    expect(cards).toHaveLength(2)
    // The first column heads the card, the status is its badge, the rest are labelled fields.
    expect(within(cards[0]).getByRole('heading', { level: 3 }).textContent).toBe('RCPT-1')
    expect(within(cards[0]).getByTestId('badge').textContent).toBe('Settled')
    expect(within(cards[0]).getByText('Amount')).toBeTruthy()
    expect(within(cards[0]).getByText('₹1500')).toBeTruthy()
  })

  it('sorts from a labelled control, since the column headings are not shown', () => {
    setPhone(true)
    render(<DataTable columns={columns} rows={rows} caption="Payment history" initialSort={{ key: 'date', dir: 'asc' }} />)
    const heading = () => screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)
    expect(heading()).toEqual(['RCPT-1', 'RCPT-2'])
    fireEvent.click(screen.getByRole('button', { name: /Sorted ascending/ }))
    expect(heading()).toEqual(['RCPT-2', 'RCPT-1'])
    fireEvent.change(screen.getByLabelText('Sort by'), { target: { value: 'amount' } })
    expect(screen.getByRole('button', { name: /Sorted descending/ })).toBeTruthy()
  })

  it('opens the record by touch and by keyboard, but lets a control inside keep its own action', () => {
    setPhone(true)
    const open = vi.fn()
    const own = vi.fn()
    const withButton = [...columns, { key: 'act', label: 'Action', render: () => <button type="button" onClick={own}>Download</button> }]
    render(<DataTable columns={withButton} rows={rows} caption="Payment history" onRowClick={open} initialSort={{ key: 'date', dir: 'asc' }} />)
    const [first] = screen.getAllByRole('listitem')
    fireEvent.click(first)
    expect(open).toHaveBeenCalledWith(rows[0])
    fireEvent.keyDown(first, { key: 'Enter' })
    expect(open).toHaveBeenCalledTimes(2)
    fireEvent.click(within(first).getByRole('button', { name: 'Download' }))
    expect(own).toHaveBeenCalledTimes(1)
    expect(open).toHaveBeenCalledTimes(2)
  })
})

describe('DataTable on a tablet or desktop', () => {
  it('keeps the sortable table, with no card list', () => {
    setPhone(false)
    render(<DataTable columns={columns} rows={rows} caption="Payment history" initialSort={{ key: 'date', dir: 'asc' }} />)
    expect(screen.getByRole('table', { name: 'Payment history' })).toBeTruthy()
    expect(screen.queryByRole('list')).toBeNull()
    expect(screen.queryByLabelText('Sort by')).toBeNull()
    expect(screen.getByRole('columnheader', { name: /Date/ }).getAttribute('aria-sort')).toBe('ascending')
  })

  it('renders the table where matchMedia does not exist', () => {
    delete window.matchMedia
    render(<DataTable columns={columns} rows={rows} caption="Payment history" />)
    expect(screen.getByRole('table')).toBeTruthy()
  })
})
