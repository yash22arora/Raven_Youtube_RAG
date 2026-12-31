import { MotionConfig } from 'motion/react'
import { BrowserRouter, Route, Routes } from 'react-router'
import { Layout } from '@/components/Layout'
import { Toaster } from '@/components/ui/sonner'
import { TooltipProvider } from '@/components/ui/tooltip'
import { ThemeProvider } from '@/lib/theme'
import { AskPage } from '@/pages/AskPage'
import { EpisodePage } from '@/pages/EpisodePage'
import { HomePage } from '@/pages/HomePage'
import { HowItWorksPage } from '@/pages/HowItWorksPage'
import { NotFoundPage } from '@/pages/NotFoundPage'
import { SpeakerCheckPage } from '@/pages/SpeakerCheckPage'

export default function App() {
  return (
    <ThemeProvider>
      <MotionConfig reducedMotion="user">
        <TooltipProvider delayDuration={150}>
          <BrowserRouter>
            <Routes>
              <Route element={<Layout />}>
                <Route index element={<HomePage />} />
                <Route path="ask" element={<AskPage />} />
                <Route path="how-it-works" element={<HowItWorksPage />} />
                <Route path="episodes/:videoId" element={<EpisodePage />} />
                {import.meta.env.DEV && (
                  <Route path="dev/speaker-check" element={<SpeakerCheckPage />} />
                )}
                <Route path="*" element={<NotFoundPage />} />
              </Route>
            </Routes>
          </BrowserRouter>
          <Toaster />
        </TooltipProvider>
      </MotionConfig>
    </ThemeProvider>
  )
}
