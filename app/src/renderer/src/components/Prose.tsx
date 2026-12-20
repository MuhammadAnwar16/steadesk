import { memo, type ComponentProps } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import CopyButton from './CopyButton'

/** Plain text of a highlighted or nested code element. */
function textOf(node: unknown): string {
  if (typeof node === 'string') return node
  if (Array.isArray(node)) return node.map(textOf).join('')
  const children = (node as { props?: { children?: unknown } } | null)?.props?.children
  return children === undefined ? '' : textOf(children)
}

function Link({ href, children }: ComponentProps<'a'>) {
  return (
    <a href={href} target="_blank" rel="noreferrer" title={href}>
      {children}
    </a>
  )
}

const components: Components = {
  a: Link,
  // Remote images would tell their server what you are reading, so link instead.
  img: ({ src, alt }) => (
    <Link href={typeof src === 'string' ? src : undefined}>{alt || 'Image'}</Link>
  ),
  pre: ({ children }) => (
    <div className="code">
      <pre>{children}</pre>
      <CopyButton text={textOf(children).replace(/\n$/, '')} label="Copy code" />
    </div>
  ),
  table: ({ children }) => (
    <div className="table-scroll">
      <table>{children}</table>
    </div>
  )
}

/** Markdown written by the model. `note` is the quieter style for thoughts along the way. */
export default memo(function Prose({ text, note }: { text: string; note?: boolean }) {
  return (
    <div className={`prose${note ? ' prose-note' : ''}`}>
      <ReactMarkdown components={components} remarkPlugins={[remarkGfm]}>
        {text}
      </ReactMarkdown>
    </div>
  )
})
