import { Button } from '@/components/ui/button'

export type Page = 'measure' | 'results' | 'tools'

const PAGES: [Page, string][] = [
  ['measure', 'Measure'],
  ['results', 'Results'],
  ['tools', 'Tools'],
]

export function TopNav({ page, onSelect }: { page: Page; onSelect: (page: Page) => void }) {
  return (
    <nav aria-label="Main" className="flex gap-1">
      {PAGES.map(([id, label]) => (
        <Button
          key={id}
          variant={page === id ? 'default' : 'ghost'}
          aria-current={page === id ? 'page' : undefined}
          onClick={() => onSelect(id)}
        >
          {label}
        </Button>
      ))}
    </nav>
  )
}
