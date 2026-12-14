// A short preview of a unit's prose, and a modal that renders the whole text
// as Markdown. The form still edits the prose as plain text.

import { Button, Modal, Stack, Text, Typography } from '@mantine/core'
import { useDisclosure } from '@mantine/hooks'
import Markdown from 'react-markdown'

/** Lines of stored prose shown on the unit before View opens the reader. */
const PREVIEW_LINES = 4

/**
 * The stored prose, clamped to four lines, and a View button. View opens a
 * modal that renders the prose as Markdown. Raw HTML in the prose is left
 * as text: the renderer is not given a raw-HTML plugin.
 */
export function UnitProse({ title, prose }: { title: string; prose: string }) {
  const [opened, { open, close }] = useDisclosure(false)
  if (!prose) return null
  return (
    <Stack gap={4}>
      <Text size="sm" lineClamp={PREVIEW_LINES} style={{ whiteSpace: 'pre-wrap' }}>
        Prose: {prose}
      </Text>
      <div>
        <Button type="button" variant="default" size="xs" onClick={open}>
          View
        </Button>
      </div>
      <Modal opened={opened} onClose={close} title={title || 'Prose'} size="xl">
        <Typography>
          <Markdown>{prose}</Markdown>
        </Typography>
      </Modal>
    </Stack>
  )
}
