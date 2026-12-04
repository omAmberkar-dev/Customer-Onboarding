import { Flag, GitBranch } from 'lucide-react'
import InfoTip from '../common/InfoTip'

// A horizontal track: the stages along one line, and a racer (an application or a drawdown) placed at the stage it has reached.
// Racers at the same stage stack. Compact, so the page's content stays in view.
const TRACK_TOP = 30
const DOT_TOP = 24
const LABEL_TOP = 37

// `kicker` and `title` are optional: a page that already has its own header passes neither, and `label` names the region.
export default function LifecycleTrack({ kicker, title, label = title, info, stages, racers, empty = 'Nothing to track yet.' }) {
  const last = stages.length - 1
  const at = (i) => (last <= 0 ? 0 : (i / last) * 100)
  const furthest = racers.reduce((max, r) => Math.max(max, r.at), 0)
  const byStage = new Map()
  racers.forEach((r) => byStage.set(r.at, [...(byStage.get(r.at) || []), r]))
  const groups = [...byStage].map(([stage, items]) => ({ at: stage, items }))

  return (
    <section className="min-w-0 px-1" aria-label={label}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        {(kicker || title) && (
          <div className="min-w-0">
            {kicker && <p className="flex items-center gap-1.5 text-[10.5px] font-semibold text-brand-700"><GitBranch size={12} aria-hidden="true" /> {kicker}</p>}
            {title && <h2 className="flex items-center text-[14px] font-bold text-navy-950">{title}{info && <InfoTip>{info}</InfoTip>}</h2>}
          </div>
        )}
        <p className="ml-auto text-[11.5px] font-semibold text-slate-600">{racers.length ? `${racers.length} on the track` : empty}</p>
      </div>

      <div className="relative mx-10 mt-1" style={{ height: 60 }}>
        <div className="absolute inset-x-0 h-1 rounded-full bg-[#d3e0f0]" style={{ top: TRACK_TOP }} />
        <div className="absolute left-0 h-1 rounded-full bg-emerald-500" style={{ top: TRACK_TOP, width: `${at(furthest)}%` }} />

        {stages.map((label, i) => (
          <div key={label} className="absolute -translate-x-1/2" style={{ left: `${at(i)}%`, top: DOT_TOP }}>
            <span className={`block size-3.5 rounded-full border-2 border-white shadow-sm ${i <= furthest ? 'bg-emerald-500' : 'bg-[#9fb6d2]'}`} aria-hidden="true" />
            {/* On a phone the names would overlap, so only the stage reached is named; the dots still show the rest. */}
            <span className={`absolute left-1/2 w-24 -translate-x-1/2 whitespace-nowrap text-center text-[10.5px] font-semibold text-slate-600 ${i === furthest ? '' : 'max-sm:hidden'}`} style={{ top: LABEL_TOP - DOT_TOP }}>{label}</span>
          </div>
        ))}

        {groups.map((g) => {
          const tone = (r) => (r.stopped ? 'border-red-300 bg-red-50 text-red-700' : r.at === last ? 'border-emerald-300 bg-emerald-50 text-emerald-800' : 'border-amber-300 bg-amber-50 text-amber-800')
          const stick = <span className="absolute left-1/2 w-px -translate-x-1/2 bg-brand-600" style={{ top: 18, height: TRACK_TOP - 18 }} aria-hidden="true" />
          if (g.items.length === 1) {
            const r = g.items[0]
            return (
              <div key={g.at} className="absolute -translate-x-1/2" style={{ left: `${at(g.at)}%`, top: 0 }} title={r.title}>
                <span className={`inline-flex items-center whitespace-nowrap rounded-md border px-1.5 py-px text-[10.5px] font-extrabold shadow-sm ${tone(r)}`}>{r.label}</span>
                {stick}
              </div>
            )
          }
          // Several on one stage: one flag with the count; hovering or focusing it lists the numbers.
          return (
            <div key={g.at} className="absolute -translate-x-1/2" style={{ left: `${at(g.at)}%`, top: 0 }}>
              <span className="field-tip field-tip--inline">
                <button type="button" aria-label={`${g.items.length} on ${stages[g.at]}: ${g.items.map((r) => r.label).join(', ')}`} className={`inline-flex items-center gap-1 rounded-md border px-1.5 py-px text-[10.5px] font-extrabold shadow-sm ${tone(g.items[0])}`}>
                  <Flag size={11} aria-hidden="true" /> {g.items.length}
                </button>
                <span role="tooltip" className={`field-tip-pop track-flag-pop ${at(g.at) < 50 ? 'track-flag-pop--start' : ''}`}>
                  <span className="field-tip-line font-semibold">{stages[g.at]}</span>
                  {g.items.map((r) => <span key={r.id} className="field-tip-line">{r.label}{r.stopped ? ' · stopped' : ''}</span>)}
                </span>
              </span>
              {stick}
            </div>
          )
        })}
      </div>
    </section>
  )
}
