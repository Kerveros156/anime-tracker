import { useEffect, useState } from 'react'
import { BookOpen, Clapperboard, ImageOff } from 'lucide-react'
import { cn } from '../lib/format'

/**
 * AniList cover image with a graceful local fallback when the image is
 * missing, offline, or blocked.
 */
export default function Cover({ src, alt = '', mediaType = 'ANIME', className = '', iconSize = 20 }) {
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    setFailed(false)
  }, [src])

  if (!src || failed) {
    const Icon = mediaType === 'MANGA' ? BookOpen : Clapperboard
    return (
      <div
        className={cn(
          'relative flex shrink-0 items-center justify-center overflow-hidden bg-gradient-to-br from-brand-500/25 via-ink-700 to-ink-800 text-brand-200/70',
          className,
        )}
        aria-label={alt ? `${alt} cover unavailable` : 'Cover unavailable'}
      >
        <div className="absolute inset-0 bg-[radial-gradient(circle_at_30%_20%,rgba(255,255,255,0.12),transparent_55%)]" />
        <Icon size={iconSize} strokeWidth={1.5} className="relative opacity-80" />
      </div>
    )
  }

  return (
    <img
      src={src}
      alt={alt}
      loading="lazy"
      decoding="async"
      referrerPolicy="no-referrer"
      onError={() => setFailed(true)}
      className={cn('shrink-0 bg-ink-800 object-cover', className)}
    />
  )
}

export function CoverFallbackIcon({ mediaType = 'ANIME', size = 18, className = '' }) {
  const Icon = mediaType === 'MANGA' ? BookOpen : Clapperboard
  return <Icon size={size} className={className} />
}

export { ImageOff }
