import { Link, NavLink, Outlet, useLocation } from 'react-router'
import { ThemeToggle } from '@/components/ThemeToggle'
import { cn } from '@/lib/utils'

const navClass = ({ isActive }: { isActive: boolean }) =>
  cn(
    'rounded-md px-3 py-1.5 text-sm transition-colors focus-visible:ring-ring focus-visible:ring-[3px] focus-visible:outline-none',
    isActive ? 'text-foreground font-medium' : 'text-muted-foreground hover:text-foreground',
  )

export function Layout() {
  const { pathname } = useLocation()
  return (
    <div className="flex min-h-svh flex-col">
      <a
        href="#main"
        className="bg-primary text-primary-foreground sr-only z-50 rounded-md px-3 py-2 focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
      >
        Skip to content
      </a>
      <header className="bg-background/85 sticky top-0 z-30 border-b backdrop-blur">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4 sm:px-6">
          <Link
            to="/"
            className="focus-visible:ring-ring rounded-md font-serif text-2xl font-semibold tracking-tight focus-visible:ring-[3px] focus-visible:outline-none"
          >
            Raven
          </Link>
          <nav aria-label="Main" className="flex items-center gap-1">
            <NavLink
              to="/"
              className={({ isActive }) => navClass({ isActive: isActive || pathname === '/ask' })}
              end
            >
              Ask
            </NavLink>
            <NavLink to="/how-it-works" className={navClass}>
              How it works
            </NavLink>
            <ThemeToggle />
          </nav>
        </div>
      </header>
      <main id="main" className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-6 sm:py-12">
        <Outlet />
      </main>
      <footer className="text-muted-foreground space-y-1 border-t px-4 py-6 text-center text-xs">
        <p>Answers are drawn from transcribed episodes and cite the exact moment.</p>
        <p>Raven works with English conversations for now. Hinglish and Hindi are next.</p>
      </footer>
    </div>
  )
}
