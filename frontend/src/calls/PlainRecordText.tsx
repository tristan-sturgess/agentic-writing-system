import { Code, Text } from '@mantine/core'

const preWrap = { whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' } as const

/** Record strings are always plain text with line breaks kept. */
export function PlainRecordText({
  children,
  size = 'sm',
  fw,
  ff,
  style,
}: {
  children: string
  size?: 'xs' | 'sm' | 'md' | 'lg' | 'xl'
  fw?: number
  ff?: string
  style?: React.CSSProperties
}) {
  return (
    <Text size={size} fw={fw} ff={ff} style={{ ...preWrap, ...style }}>
      {children}
    </Text>
  )
}

/** JSON or pretty-printed JSON text in a monospace block. */
export function RecordJsonBlock({ text }: { text: string }) {
  return (
    <Code block style={preWrap} ff="monospace">
      {text}
    </Code>
  )
}
