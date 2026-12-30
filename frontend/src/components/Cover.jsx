import { useEffect, useState } from 'react'
import { BookOpen, Clapperboard, ImageOff } from 'lucide-react'
import { cn } from '../lib/format'

/**
 * AniList serves the same cover filename at several sizes. List thumbnails
 * only need the 230px `medium` (or 100px `small`) rendition instead of the
 * full 460px+ original, which makes search results and lists load far faster.
 * Non-AniList or unrecognised URLs are returned untouched.
 */
export function sizedCoverUrl(src, size = 'card') {
  if (!src || size === 'hero') return src
  const segment = size === 'thumb' ? 'small' : 'medium'
  return String(src).replace(
    /\/(cover|banner)\/(?:extraLarge|large|medium|small)\//,
    `/$1/${segment}/`,
  )
}

/**
 * AniList cover image with a graceful local fallback when the image is
 * missing, offline, or blocked.
 *
 * `size`: 'thumb' (<= ~100px CSS width), 'card' (lists/grids, default) or
 * 'hero' (large detail views that want the original artwork).
 */
export default function Cover({
  src,
  alt = '',
  mediaType = 'ANIME',
  className = '',
  iconSize = 20,
  size = 'card',
}) {
  const [failedSrc, setFailedSrc] = useState(null)
  const [useOriginal, setUseOriginal] = useState(false)

  useEffect(() => {
    setUseOriginal(false)
    setFailedSrc(null)
  }, [src, size])

  const optimizedSrc = sizedCoverUrl(src, size)
  const activeSrc = useOriginal ? src : optimizedSrc

  if (!src || failedSrc === activeSrc) {
    const Icon = mediaType === 'MANGA' ? BookOpen : Clapperboard
    return (
      <div
        className={cn(
          'relative flex shrink-0 items-center justify-center overflow-hidden bg-paper-200 text-ink-500',
          className,
        )}
        style={{
          backgroundImage: 'radial-gradient(circle at 1px 1px, rgb(var(--ink) / 0.14) 1px, transparent 0)',
          backgroundSize: '8px 8px',
        }}
        aria-label={alt ? `${alt} cover unavailable` : 'Cover unavailable'}
      >
        <Icon size={iconSize} strokeWidth={1.5} className="relative opacity-80" />
      </div>
    )
  }

  return (
    <img
      src={activeSrc}
      alt={alt}
      loading="lazy"
      decoding="async"
      draggable={false}
      referrerPolicy="no-referrer"
      onError={() => {
        // If a resized rendition is missing, fall back to the original URL.
        if (!useOriginal && optimizedSrc !== src) {
          setUseOriginal(true)
        } else {
          setFailedSrc(activeSrc)
        }
      }}
      className={cn('shrink-0 bg-paper-200 object-cover', className)}
    />
  )
}

export function CoverFallbackIcon({ mediaType = 'ANIME', size = 18, className = '' }) {
  const Icon = mediaType === 'MANGA' ? BookOpen : Clapperboard
  return <Icon size={size} className={className} />
}

export { ImageOff }
