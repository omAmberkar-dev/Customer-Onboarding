import { Link } from 'react-router-dom'
import { ArrowLeft } from 'lucide-react'
import { Illustration } from '../components/common/Illustration'
import Footer from '../components/layout/Footer'
import PageContainer from '../components/layout/PageContainer'
import AppLogo from '../components/common/AppLogo'
import useAuth from '../hooks/useAuth'
import { homeForStage } from '../utils/stages'

export default function NotFoundPage() {
  const { isAuthenticated, stage } = useAuth()
  const homePath = homeForStage(stage)
  return (
    <div className="relative flex min-h-screen flex-col overflow-hidden bg-[#f4f7fb]">
      <div className="pointer-events-none absolute -right-28 top-20 size-96 rounded-full border-[60px] border-[#d3e7fa]/50" aria-hidden="true" />
      <header className="relative z-10 border-b border-slate-200 bg-white px-5 py-3 sm:px-8">
        <AppLogo compact />
      </header>
      <main className="relative z-10 grid flex-1 place-items-center py-4">
        <PageContainer className="max-w-2xl">
          <section className="rounded-xl border border-[#b7d4f5]/80 bg-white px-4 py-5 text-center shadow-[0_6px_18px_rgb(11_55_104/0.12)] sm:px-10">
            <Illustration name="search" size={200} className="mx-auto" />
            <p className="eyebrow mt-3">Error 404</p>
            <h1 className="mt-2 text-2xl font-extrabold tracking-[-0.035em] text-navy-950">Page not found</h1>
            <p className="mx-auto mt-3 max-w-md text-sm leading-6 text-slate-600">The page you’re looking for doesn’t exist or may have moved.</p>
            <Link
              to={isAuthenticated ? homePath : '/'}
              className="mt-3 inline-flex min-h-8 items-center gap-2 rounded-md bg-brand-600 px-4 text-[13px] font-semibold text-white transition hover:bg-brand-700"
            >
              <ArrowLeft size={17} /> Return home
            </Link>
          </section>
        </PageContainer>
      </main>
      <Footer />
    </div>
  )
}
