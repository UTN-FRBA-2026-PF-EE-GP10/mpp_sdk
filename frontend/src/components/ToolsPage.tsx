import type { ReactNode } from 'react'
import { Button } from '@/components/ui/button'

export type Tool = 'manual' | 'pico' | 'checklist' | 'positions' | 'camera'

/** The expert pages, one at a time. The caller renders the chosen one. */
export function ToolsPage({
  tool,
  onSelect,
  canCreateChecklist,
  children,
}: {
  tool: Tool
  onSelect: (tool: Tool) => void
  canCreateChecklist: boolean
  children: ReactNode
}) {
  const tools: [Tool, string][] = [
    ['manual', 'Manual measure'],
    ['pico', 'Pico Config'],
    ['positions', 'Mount positions'],
    ['camera', 'Camera'],
    ...(canCreateChecklist ? ([['checklist', 'New checklist']] as [Tool, string][]) : []),
  ]
  return (
    <>
      <div role="group" aria-label="Tool" className="flex flex-wrap gap-2 print:hidden">
        {tools.map(([id, label]) => (
          <Button
            key={id}
            variant={tool === id ? 'secondary' : 'outline'}
            size="sm"
            aria-pressed={tool === id}
            onClick={() => onSelect(id)}
          >
            {label}
          </Button>
        ))}
      </div>
      {children}
    </>
  )
}
