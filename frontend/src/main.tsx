import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import {
  Activity, ArrowLeftRight, Boxes, ChartNoAxesCombined, CircleDollarSign, FlaskConical, GitBranch, LayoutDashboard,
  ListTree, Menu, Moon, PanelLeftClose, PanelLeftOpen, RefreshCw, ShieldAlert, ShieldCheck, Sun, X,
} from 'lucide-react'
import { lazy, StrictMode, Suspense, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Link, NavLink, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { useData } from './api'
import { Badge, Skeleton } from './ui'
import './style.css'

const Overview = lazy(() => import('./pages/Overview'))
const Models = lazy(() => import('./pages/Models'))
const Routing = lazy(() => import('./pages/Routing'))
const Evaluations = lazy(() => import('./pages/Evaluations'))
const Failures = lazy(() => import('./pages/Failures'))
const Policies = lazy(() => import('./pages/Policies'))
const Traces = lazy(() => import('./pages/Traces'))
const Playground = lazy(() => import('./pages/Playground'))
const Cost = lazy(() => import('./pages/Cost'))

const groups = [
  { label: 'Monitor', entries: [
    { to: '/', name: 'Overview', icon: LayoutDashboard, page: Overview },
    { to: '/models', name: 'Models', icon: Boxes, page: Models },
    { to: '/traces', name: 'Execution traces', icon: ListTree, page: Traces },
    { to: '/failures', name: 'Failures', icon: ShieldAlert, page: Failures },
    { to: '/cost', name: 'Cost & quota', icon: CircleDollarSign, page: Cost },
  ] },
  { label: 'Evaluate', entries: [
    { to: '/routing', name: 'Adaptive routing', icon: GitBranch, page: Routing },
    { to: '/evaluations', name: 'Evaluations', icon: FlaskConical, page: Evaluations },
    { to: '/policies', name: 'Policy comparison', icon: ArrowLeftRight, page: Policies },
    { to: '/playground', name: 'Playground', icon: ChartNoAxesCombined, page: Playground },
  ] },
]
const pages = groups.flatMap(group => group.entries)
const client = new QueryClient({ defaultOptions: {
  queries: { staleTime: 20_000, gcTime: 120_000, retry: false, refetchOnWindowFocus: false }, mutations: { retry: false },
} })

function Shell() {
  const [theme, setTheme] = useState(() => localStorage.getItem('agentguard-theme') === 'light' ? 'light' : 'dark')
  const [compact, setCompact] = useState(() => localStorage.getItem('agentguard-sidebar') === 'compact')
  const [mobileOpen, setMobileOpen] = useState(false)
  const location = useLocation()
  const current = pages.find(page => page.to === '/' + (location.pathname.split('/')[1] ?? '')) ?? pages[0]
  const health = useData<{ status: string; sqlite_ready: boolean; groq_enabled: boolean }>('/health')
  useEffect(() => {
    document.documentElement.dataset.theme = theme
    localStorage.setItem('agentguard-theme', theme)
  }, [theme])
  useEffect(() => {
    localStorage.setItem('agentguard-sidebar', compact ? 'compact' : 'expanded')
  }, [compact])
  useEffect(() => {
    document.title = `${current.name} · AgentGuard AI`
  }, [current])
  useEffect(() => {
    if (!mobileOpen) return
    const close = (event: KeyboardEvent) => { if (event.key === 'Escape') setMobileOpen(false) }
    document.addEventListener('keydown', close)
    return () => document.removeEventListener('keydown', close)
  }, [mobileOpen])
  return <div className={`shell ${compact ? 'compact-nav' : ''} ${mobileOpen ? 'open-nav' : ''}`}>
    <a className="skip" href="#content">Skip to content</a>
    {mobileOpen && <button className="nav-overlay" type="button" aria-label="Close navigation" onClick={() => setMobileOpen(false)} />}
    <aside className="sidebar" aria-label="Workspace">
      <Link className="brand" to="/" onClick={() => setMobileOpen(false)}><span className="brand-icon"><ShieldCheck size={21} /></span><span className="brand-copy">AgentGuard<span>AI reliability console</span></span></Link>
      <button type="button" className="icon-button nav-dismiss" onClick={() => setMobileOpen(false)} aria-label="Close sidebar"><X size={18} /></button>
      <nav id="sidebar-nav" aria-label="Dashboard navigation">
        {groups.map(group => <section key={group.label}><h2>{group.label}</h2>
          {group.entries.map(({ to, name, icon: Icon }) => <NavLink end={to === '/'} className="nav-item" key={to} to={to}
            onClick={() => setMobileOpen(false)} aria-label={name} title={name}><Icon size={18} /><span>{name}</span></NavLink>)}
        </section>)}
      </nav>
      <footer className="sidebar-foot"><div><Activity size={16} /><span>Local workspace</span></div><button type="button" className="icon-button desktop-toggle"
        aria-label={compact ? 'Expand sidebar' : 'Collapse sidebar'} onClick={() => setCompact(!compact)}>{compact ? <PanelLeftOpen size={17} /> : <PanelLeftClose size={17} />}</button></footer>
    </aside>
    <div className="workspace">
      <div className="topbar"><div className="breadcrumb"><button type="button" className="icon-button mobile-toggle" aria-label="Open navigation"
        aria-expanded={mobileOpen} aria-controls="sidebar-nav" onClick={() => setMobileOpen(true)}><Menu size={20} /></button><span>Workspace</span><span className="slash">/</span><strong>{current.name}</strong></div>
        <div className="top-actions">
          <span className="backend-indicator"><Badge value={health.isError ? 'unavailable' : health.data?.sqlite_ready ? 'available' : 'unknown'} />
          <span>API</span></span>
          <button className="icon-button" type="button" title="Refresh data" aria-label="Refresh data" onClick={() => { void client.invalidateQueries() }}><RefreshCw size={17} /></button>
          <button className="icon-button" type="button" title="Toggle color theme" aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
            onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}>{theme === 'dark' ? <Sun size={17} /> : <Moon size={17} />}</button>
        </div>
      </div>
      <main id="content" tabIndex={-1}><Suspense fallback={<Skeleton />}><Routes>
        {pages.map(({ to, page: Page }) => <Route key={to} path={to === '/routing' || to === '/traces' ? `${to}/:id?` : to} element={<Page />} />)}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes></Suspense></main>
    </div>
  </div>
}

createRoot(document.getElementById('root')!).render(
  <StrictMode><QueryClientProvider client={client}><BrowserRouter><Shell /></BrowserRouter></QueryClientProvider></StrictMode>,
)
