// The shape of the state Python sends (actions.view in actions.py).

/** One state of the program: the open one, or an older one. */
export interface ProgramFile {
  id: string
  name: string
  label: string
  saved_by: string
  saved_on: string
  unsaved: boolean
}

/** A numbered version. Most hubs now keep saves without numbering them. */
export interface Version {
  version: number
  saved_by: string
  saved_on: string
  comment: string
  suggested: boolean
}

export interface Step {
  method: string
  tool: string
  figures: string
  times: number
  sides: string[]
  paths: { setup: string }[]
}

/** One area of the part, with what cut it before and what cuts it now. */
export interface Area {
  id: string
  title: string
  status: 'new' | 'replaced' | 'changed' | 'gone'
  sure: boolean
  before: Step[]
  now: Step[]
  also: string[]
  names: string[]
  group: 'rough' | 'finish' | 'edge' | 'hole'
  switched: '' | 'on' | 'off'
}

export interface Comparison {
  job: string
  before: ProgramFile
  after: ProgramFile
  warnings: string[]
  areas: Area[]
  check: string[]
}

export interface Note {
  text?: string
  hidden?: boolean
}

export interface AppState {
  job: ProgramFile | null
  versions: Version[]
  olderOpen: number
  progress: string
  error: string
  notice: string
  comparison: Comparison | null
  summary: string[]
  headlines: [string, string][]
  /** Addresses by `shotId`, only of the steps that have a picture. */
  pictures: Record<string, string>
  /** Around cuts too small to see, by `shotId`: x, y and size, as parts of the picture. */
  rings: Record<string, [number, number, number][]>
  /** The areas shown with the part cut open. */
  cut: string[]
  notes: Record<string, Note>
  theme: 'light' | 'dark'
}
