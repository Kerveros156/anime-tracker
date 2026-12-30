import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  CalendarClock,
  Check,
  Copy,
  Cpu,
  ListOrdered,
  Loader2,
  MessageSquare,
  Pencil,
  Send,
  Sparkles,
  Square,
  Trash2,
  Wrench,
  X,
} from 'lucide-react'
import { api, streamNdjson } from '../api'
import { cn, formatChatTime } from '../lib/format'
import EngineBanner from './EngineBanner'
import Markdown from './Markdown'

const TOOL_ICONS = {
  get_my_watching_list: Activity,
  get_my_rankings: ListOrdered,
  get_upcoming_releases: CalendarClock,
  search_anilist: MessageSquare,
  add_or_update_entry: Pencil,
  set_rank: ListOrdered,
}

const SUGGESTIONS = [
  {
    icon: CalendarClock,
    title: "What's airing soon?",
    desc: 'Next 30 days across my list',
    prompt: "What's airing in the next 30 days from my list?",
  },
  {
    icon: Activity,
    title: 'What am I behind on?',
    desc: 'Unfinished episodes and chapters',
    prompt: 'What am I behind on right now?',
  },
  {
    icon: ListOrdered,
    title: 'Show my top 5',
    desc: 'Rankings and what I liked',
    prompt: 'Show me my top 5 ranked entries and what I liked about them.',
  },
  {
    icon: Pencil,
    title: 'Update my progress',
    desc: 'Just say what you finished',
    draft: 'I finished ',
  },
]

function ToolBadge({ tool }) {
  const Icon = TOOL_ICONS[tool.name] || Wrench
  const status = tool.status || 'done'
  const running = status === 'running'
  const failed = status === 'error'
  return (
    <span
      title={tool.summary || tool.error || tool.label}
      className={cn(
        'inline-flex max-w-full items-center gap-1.5 rounded-md border-[1.5px] px-2 py-1 font-mono text-[10.5px] font-medium leading-none',
        failed
          ? 'border-amber-700/40 bg-amber-100/70 text-amber-900'
          : 'border-ink/20 bg-paper-50 text-ink-700',
      )}
    >
      {running ? (
        <Loader2 size={11} className="shrink-0 animate-spin text-brand-600" />
      ) : failed ? (
        <AlertTriangle size={11} className="shrink-0 text-amber-700" />
      ) : (
        <Icon size={11} className="shrink-0 text-brand-600" />
      )}
      <span className="shrink-0">{tool.label || 'Used a tool'}</span>
      {tool.summary && (
        <span className="hidden max-w-[190px] truncate text-ink-500 sm:inline">· {tool.summary}</span>
      )}
    </span>
  )
}

function TypingDots() {
  return (
    <span className="inline-flex items-center gap-1">
      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-brand-600 [animation-delay:-0.3s]" />
      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-brand-600 [animation-delay:-0.15s]" />
      <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-brand-600" />
    </span>
  )
}

function LiveStatus({ tools }) {
  const running = tools.some((tool) => tool.status === 'running')
  let text = 'Thinking'
  if (running) text = 'Working on it'
  else if (tools.length > 0) text = 'Writing your answer'
  return (
    <div className="flex items-center gap-2 font-mono text-[10.5px] uppercase tracking-wider text-ink-500">
      <TypingDots />
      <span>{text}…</span>
    </div>
  )
}

function AssistantMessage({ message }) {
  const [copied, setCopied] = useState(false)
  const toolCalls = Array.isArray(message.tool_calls) ? message.tool_calls : []

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(message.content || '')
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1600)
    } catch {
      // Clipboard may be blocked by browser permissions; fail quietly.
    }
  }

  return (
    <div className="group flex animate-fade-in gap-3 sm:gap-3.5">
      <div className="seal mt-0.5 h-8 w-8 -rotate-2">
        <Sparkles size={14} strokeWidth={2.2} />
      </div>
      <div className="min-w-0 flex-1 pt-0.5">
        {toolCalls.length > 0 && (
          <div className="mb-2.5 flex flex-wrap gap-1.5">
            {toolCalls.map((tool, index) => (
              <ToolBadge key={tool.id || `${tool.name}-${index}`} tool={tool} />
            ))}
          </div>
        )}
        <Markdown>{message.content}</Markdown>
        <div className="mt-2.5 flex flex-wrap items-center gap-x-2.5 gap-y-1 font-mono text-[10px] text-ink-500 transition-opacity sm:opacity-0 sm:group-hover:opacity-100">
          <span>{formatChatTime(message.created_at)}</span>
          {message.model_used && (
            <>
              <span className="h-1 w-1 rounded-full bg-ink-300" />
              <span className="max-w-[180px] truncate">{message.model_used}</span>
            </>
          )}
          <button
            type="button"
            onClick={handleCopy}
            className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-ink-500 transition-colors hover:bg-paper-200 hover:text-ink"
            aria-label="Copy reply"
          >
            {copied ? <Check size={11} className="text-emerald-700" /> : <Copy size={11} />}
            {copied ? 'Copied' : 'Copy'}
          </button>
        </div>
      </div>
    </div>
  )
}

function SkeletonMessages() {
  return (
    <div className="space-y-7 py-2">
      {[0, 1, 2].map((index) => (
        <div key={index} className={cn('flex gap-3.5', index === 1 && 'justify-end')}>
          {index !== 1 && <div className="shimmer h-8 w-8 shrink-0 rounded-lg" />}
          <div className={cn('space-y-2.5', index === 1 ? 'w-[55%]' : 'flex-1')}>
            <div
              className={cn('shimmer h-3.5 rounded-md', index === 1 ? 'ml-auto w-full' : index === 2 ? 'w-[78%]' : 'w-[92%]')}
            />
            <div className="shimmer h-3.5 w-[64%] rounded-md" />
            {index !== 1 && <div className="shimmer h-3.5 w-[46%] rounded-md" />}
          </div>
        </div>
      ))}
    </div>
  )
}

export default function ChatView({
  activeModel,
  settings,
  ollamaOnline,
  modelInstalled,
  models,
  refreshPs,
  onDataChanged,
  onRetryConnection,
  onOpenSettings,
  onManageModels,
  notify,
}) {
  const [messages, setMessages] = useState([])
  const [loadingMessages, setLoadingMessages] = useState(true)
  const [loadError, setLoadError] = useState(null)
  const [input, setInput] = useState('')
  const [streaming, setStreaming] = useState(false)
  const [live, setLive] = useState({ content: '', thinkingChars: 0, tools: [] })
  const [error, setError] = useState(null)
  const [clearing, setClearing] = useState(false)

  const scrollRef = useRef(null)
  const textareaRef = useRef(null)
  const nearBottomRef = useRef(true)
  const abortRef = useRef(null)
  const liveRef = useRef(live)
  liveRef.current = live

  const reloadMessages = useCallback(async () => {
    try {
      const data = await api.getChatMessages()
      setMessages(Array.isArray(data) ? data : [])
      setLoadError(null)
      return data
    } catch (err) {
      setLoadError(err?.message || 'Could not load your chat history.')
      return null
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    setLoadingMessages(true)
    api
      .getChatMessages()
      .then((data) => {
        if (cancelled) return
        setMessages(Array.isArray(data) ? data : [])
        setLoadingMessages(false)
        nearBottomRef.current = true
      })
      .catch((err) => {
        if (cancelled) return
        setLoadError(err?.message || 'Could not load your chat history.')
        setLoadingMessages(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(
    () => () => {
      abortRef.current?.abort()
    },
    [],
  )

  useEffect(() => {
    const el = textareaRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 168)}px`
  }, [input])

  useEffect(() => {
    if (loadingMessages) return
    if (streaming || (messages.length > 0 && nearBottomRef.current)) {
      const el = scrollRef.current
      if (el) el.scrollTop = el.scrollHeight
    }
  }, [messages, live, streaming, loadingMessages, error])

  const handleScroll = () => {
    const el = scrollRef.current
    if (!el) return
    nearBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 150
  }

  const stopGeneration = () => {
    abortRef.current?.abort()
  }

  const sendMessage = async (overrideText) => {
    const text = String(overrideText ?? input).trim()
    if (!text || streaming) return
    if (overrideText === undefined) setInput('')
    setError(null)
    setLoadError(null)

    const controller = new AbortController()
    abortRef.current = controller
    const tempId = `temp-${Date.now()}`
    const tempUser = {
      id: tempId,
      role: 'user',
      content: text,
      tool_calls: [],
      model_used: null,
      created_at: new Date().toISOString(),
    }
    nearBottomRef.current = true
    setMessages((prev) => [...prev, tempUser])
    setLive({ content: '', thinkingChars: 0, tools: [] })
    setStreaming(true)

    let finalReceived = false
    let streamError = null
    let aborted = false

    try {
      await streamNdjson('/api/chat/stream', {
        body: { message: text, model: activeModel },
        signal: controller.signal,
        onEvent: (event) => {
          switch (event.type) {
            case 'start':
              setMessages((prev) => prev.map((m) => (m.id === tempId ? event.user_message : m)))
              break
            case 'thinking':
              setLive((prev) => ({ ...prev, thinkingChars: prev.thinkingChars + (event.content?.length || 0) }))
              break
            case 'delta':
              setLive((prev) => ({ ...prev, content: prev.content + (event.content || '') }))
              break
            case 'tool_start':
              setLive((prev) => ({
                ...prev,
                tools: [
                  ...prev.tools,
                  { id: event.id, name: event.name, label: event.label, status: 'running' },
                ],
              }))
              break
            case 'tool_result':
              setLive((prev) => ({
                ...prev,
                tools: prev.tools.map((tool) =>
                  tool.id === event.id
                    ? {
                        ...tool,
                        status: event.ok ? 'done' : 'error',
                        summary: event.summary,
                        error: event.error,
                      }
                    : tool,
                ),
              }))
              break
            case 'done':
              finalReceived = true
              setMessages((prev) => [...prev, event.message])
              setLive({ content: '', thinkingChars: 0, tools: [] })
              break
            case 'error':
              streamError = event.message || 'Something went wrong while generating a reply.'
              break
            default:
              break
          }
        },
      })
    } catch (err) {
      if (err?.name === 'AbortError') {
        aborted = true
      } else {
        streamError = err?.message || 'Something went wrong while chatting.'
      }
    }

    if (!finalReceived) {
      if (streamError) setError(streamError)
      await reloadMessages()
    }
    if (abortRef.current === controller) abortRef.current = null
    setLive({ content: '', thinkingChars: 0, tools: [] })
    setStreaming(false)
    refreshPs?.()
    if (!aborted) onDataChanged?.()
  }

  const handleKeyDown = (event) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      if (!streaming) sendMessage()
    }
  }

  const handleClearChat = async () => {
    if (streaming || clearing) return
    if (!window.confirm('Clear the whole conversation? This removes saved messages from your local database.')) return
    setClearing(true)
    try {
      await api.clearChatMessages()
      setMessages([])
      setError(null)
      nearBottomRef.current = true
      if (scrollRef.current) scrollRef.current.scrollTop = 0
      notify?.('Chat history cleared.', 'info')
    } catch (err) {
      notify?.(err?.message || 'Could not clear chat history.', 'error')
    } finally {
      setClearing(false)
    }
  }

  const hasMessages = messages.length > 0 || streaming
  const currentModel = activeModel || settings?.default_model || 'gemma4:12b'

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="shrink-0 px-3 pt-3 sm:px-4 lg:px-8">
        <div className="mx-auto max-w-3xl">
          <EngineBanner
            ollamaOnline={ollamaOnline}
            modelInstalled={modelInstalled}
            activeModel={activeModel}
            defaultModel={settings?.default_model}
            onRetry={onRetryConnection}
            onManageModels={onManageModels}
          />
        </div>
      </div>

      {hasMessages && !loadingMessages && (
        <div className="mx-auto flex w-full max-w-3xl shrink-0 items-center justify-between px-4 pb-0 pt-3 font-mono text-[10px] uppercase tracking-wider text-ink-500 sm:px-6">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-600" />
            Conversation saved locally
          </span>
          <button
            type="button"
            onClick={handleClearChat}
            disabled={streaming || clearing}
            className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-ink-500 transition-colors hover:bg-paper-200 hover:text-ink disabled:opacity-40"
          >
            {clearing ? <Loader2 size={12} className="animate-spin" /> : <Trash2 size={12} />}
            Clear chat
          </button>
        </div>
      )}

      <div ref={scrollRef} onScroll={handleScroll} className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex min-h-full w-full max-w-3xl flex-col px-4 pb-6 pt-5 sm:px-6">
          {loadingMessages ? (
            <SkeletonMessages />
          ) : !hasMessages ? (
            <div className="flex flex-1 flex-col items-center justify-center py-8 text-center">
              <div className="relative mb-6">
                <div className="absolute left-1/2 top-1/2 h-20 w-20 -translate-x-1/2 -translate-y-1/2 rotate-6 rounded-[18px] border-[1.5px] border-ink/25 bg-paper-200" />
                <div className="seal relative h-16 w-16 -rotate-3 animate-floaty">
                  <Sparkles size={27} strokeWidth={2.1} />
                </div>
              </div>
              <p className="flex items-center gap-2 font-mono text-[10px] font-semibold uppercase tracking-[0.24em] text-brand-700">
                <span className="h-px w-6 bg-brand-600" />
                Your local AI tracker
                <span className="h-px w-6 bg-brand-600" />
              </p>
              <h2 className="mt-3 font-display text-[32px] font-extrabold leading-[1.05] tracking-tight text-ink sm:text-[42px]">
                What are we <span className="text-brand-600">watching</span> next?
              </h2>
              <p className="mt-3.5 max-w-xl text-[13.5px] leading-relaxed text-ink-600">
                Ask about your list, air dates or rankings, or just tell Tracker to update your progress in
                plain English. It runs locally on{' '}
                <span className="rounded-md border border-ink/15 bg-paper-200 px-1.5 py-0.5 font-mono text-[11.5px] font-medium text-ink-800">
                  {currentModel}
                </span>
                .
              </p>

              <div className="mt-8 grid w-full max-w-2xl grid-cols-1 gap-3 sm:grid-cols-2">
                {SUGGESTIONS.map((suggestion, index) => {
                  const Icon = suggestion.icon
                  return (
                    <button
                      key={suggestion.title}
                      type="button"
                      onClick={() => {
                        if (!suggestion.draft) {
                          sendMessage(suggestion.prompt)
                          return
                        }
                        setInput((current) => current || suggestion.draft)
                        textareaRef.current?.focus()
                      }}
                      disabled={streaming}
                      className="group relative flex items-center gap-3 rounded-xl border-[1.5px] border-ink/20 bg-paper-50 px-3.5 py-3 text-left shadow-card transition-all duration-150 hover:-translate-y-0.5 hover:border-ink hover:shadow-ink disabled:pointer-events-none disabled:opacity-50"
                    >
                      <span className="font-mono text-[10px] font-semibold text-brand-600">
                        {String(index + 1).padStart(2, '0')}
                      </span>
                      <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border-[1.5px] border-ink/20 bg-paper-100 text-brand-600 transition-colors group-hover:border-brand-700 group-hover:bg-brand-500 group-hover:text-brand-fg">
                        <Icon size={16} />
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-[13px] font-semibold text-ink">
                          {suggestion.title}
                        </span>
                        <span className="mt-0.5 block truncate text-[11.5px] text-ink-500">
                          {suggestion.desc}
                        </span>
                      </span>
                    </button>
                  )
                })}
              </div>
              <p className="mt-6 max-w-lg font-mono text-[10px] uppercase leading-relaxed tracking-wider text-ink-500">
                Tool-powered · Tracker checks your SQLite list and AniList before answering factual questions.
              </p>
            </div>
          ) : (
            <div className="space-y-7 pb-2">
              {messages.map((message) =>
                message.role === 'user' ? (
                  <div key={message.id} className="flex animate-fade-in justify-end">
                    <div className="chat-user-bubble max-w-[90%] whitespace-pre-wrap break-words rounded-xl rounded-br-sm border-[1.5px] px-4 py-3 text-[14.5px] leading-relaxed shadow-tiny sm:max-w-[80%]">
                      {message.content}
                    </div>
                  </div>
                ) : (
                  <AssistantMessage key={message.id} message={message} />
                ),
              )}

              {streaming && (
                <div className="flex animate-fade-in gap-3 sm:gap-3.5">
                  <div className="seal mt-0.5 h-8 w-8 -rotate-2">
                    <Sparkles size={14} strokeWidth={2.2} />
                  </div>
                  <div className="min-w-0 flex-1 pt-0.5">
                    {live.tools.length > 0 && (
                      <div className="mb-2.5 flex flex-wrap gap-1.5">
                        {live.tools.map((tool) => (
                          <ToolBadge key={tool.id} tool={tool} />
                        ))}
                      </div>
                    )}
                    {live.content ? (
                      <>
                        <Markdown>{live.content}</Markdown>
                        <span className="ml-0.5 inline-block h-4 w-[2px] animate-blink rounded-full bg-brand-600 align-text-bottom" />
                      </>
                    ) : (
                      <div className="pt-1">
                        <LiveStatus tools={live.tools} />
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      <div className="shrink-0 px-3 pb-3 sm:px-4 sm:pb-4 lg:px-8 lg:pb-6">
        <div className="mx-auto max-w-3xl">
          {loadError && (
            <div
              role="alert"
              className="mb-2.5 flex items-center justify-between gap-3 rounded-xl border-[1.5px] border-dashed border-amber-700/50 bg-amber-100/70 px-4 py-2.5 text-[12.5px] text-amber-950"
            >
              <span>{loadError}</span>
              <button
                type="button"
                onClick={() => reloadMessages()}
                className="shrink-0 rounded-lg border-[1.5px] border-amber-800/35 bg-paper-50 px-2.5 py-1 font-mono text-[10px] font-semibold uppercase tracking-wide hover:bg-amber-100"
              >
                Retry
              </button>
            </div>
          )}

          {error && (
            <div
              role="alert"
              className="mb-2.5 flex items-start gap-2.5 rounded-xl border-[1.5px] border-rose-700/30 bg-rose-100/70 px-3.5 py-3 text-[12.5px] leading-relaxed text-rose-950"
            >
              <AlertCircle size={16} className="mt-0.5 shrink-0 text-rose-700" />
              <div className="min-w-0 flex-1">{error}</div>
              <button
                type="button"
                onClick={() => setError(null)}
                className="-mr-1 -mt-0.5 shrink-0 rounded-lg p-1 text-rose-700/70 transition-colors hover:bg-rose-200/60 hover:text-rose-900"
                aria-label="Dismiss error"
              >
                <X size={14} />
              </button>
            </div>
          )}

          <div className="rounded-2xl border-[1.5px] border-ink bg-paper-50 shadow-lift transition-all focus-within:border-brand-600 focus-within:shadow-ink-lg">
            <div className="flex items-end gap-1.5">
              <textarea
                ref={textareaRef}
                rows={1}
                value={input}
                onChange={(event) => setInput(event.target.value)}
                onKeyDown={handleKeyDown}
                placeholder="Message Tracker…"
                aria-label="Message Tracker"
                autoFocus
                className="composer-textarea max-h-[168px] min-h-[50px] flex-1 resize-none bg-transparent px-4 pb-2 pt-3.5 text-[14.5px] leading-relaxed text-ink placeholder:text-ink-500/70 sm:px-5"
              />
              <div className="p-2">
                {streaming ? (
                  <button
                    type="button"
                    onClick={stopGeneration}
                    aria-label="Stop generating"
                    title="Stop generating"
                    className="chat-stop-btn flex h-10 w-10 items-center justify-center rounded-lg border-[1.5px] shadow-ink transition-all active:translate-x-px active:translate-y-px active:shadow-none"
                  >
                    <Square size={13} fill="currentColor" />
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => sendMessage()}
                    disabled={!input.trim()}
                    aria-label="Send message"
                    title="Send message (Enter)"
                    className="chat-send-btn flex h-10 w-10 items-center justify-center rounded-lg border-[1.5px] shadow-ink transition-all hover:-translate-x-px hover:-translate-y-px hover:shadow-ink-lg active:translate-x-px active:translate-y-px active:shadow-none disabled:cursor-not-allowed disabled:border-ink/20 disabled:bg-paper-200 disabled:text-ink-400 disabled:shadow-none"
                  >
                    <Send size={16} />
                  </button>
                )}
              </div>
            </div>
            <div className="flex items-center justify-between gap-3 border-t border-ink/10 px-4 pb-2.5 pt-2 font-mono text-[10px] text-ink-500 sm:px-5">
              <button
                type="button"
                onClick={onOpenSettings}
                className="inline-flex min-w-0 items-center gap-1.5 truncate transition-colors hover:text-brand-700"
                title="Engine settings"
              >
                <Cpu size={11} className="shrink-0" />
                <span className="truncate">{currentModel}</span>
                {settings?.num_ctx && (
                  <span className="shrink-0 text-ink-400">· {Math.round(settings.num_ctx / 1024)}K ctx</span>
                )}
              </button>
              <span className="hidden shrink-0 sm:inline">Enter to send · Shift+Enter for a new line</span>
            </div>
          </div>
          <p className="mt-2 hidden text-center font-mono text-[9.5px] uppercase tracking-wider text-ink-500 sm:block">
            Local models can make mistakes — Tracker verifies list and AniList facts with tools first.
          </p>
        </div>
      </div>
    </div>
  )
}
