import { Component, lazy, Suspense, type ReactNode } from 'react'
import { useReducedMotion } from 'motion/react'
import { useTheme } from '@/lib/theme'

// The shader library is only needed on the thinking strip and the how-it-works page.
const Dithering = lazy(() =>
  import('@paper-design/shaders-react').then((m) => ({ default: m.Dithering })),
)

export type DitherShape = 'simplex' | 'warp' | 'dots' | 'wave' | 'ripple' | 'swirl' | 'sphere'

// The shader wants hex, not oklch: these are --background and --primary from index.css as hex.
const COLORS = {
  light: { back: '#fbfaf7', front: '#4a3fb0' },
  dark: { back: '#15161c', front: '#a5a0ee' },
}

class Quiet extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  render() {
    return this.state.failed ? null : this.props.children
  }
}

interface DitherProps {
  shape?: DitherShape
  /** Pixel size of the dither grid; bigger reads as chunkier. */
  size?: number
  speed?: number
  scale?: number
  className?: string
}

/** Decorative dithering field in the site's colours. Frozen for people who prefer less motion. */
export function Dither({
  shape = 'warp',
  size = 3,
  speed = 0.6,
  scale = 1,
  className,
}: DitherProps) {
  const reduce = useReducedMotion()
  const { resolved } = useTheme()
  const { back, front } = COLORS[resolved]
  return (
    <div aria-hidden className={className}>
      <Quiet>
        <Suspense fallback={null}>
          <Dithering
            width="100%"
            height="100%"
            colorBack={back}
            colorFront={front}
            shape={shape}
            type="4x4"
            size={size}
            scale={scale}
            speed={reduce ? 0 : speed}
            minPixelRatio={1}
            maxPixelCount={900_000}
          />
        </Suspense>
      </Quiet>
    </div>
  )
}
