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
  /** Addresses by area id; '' where there is no picture. */
  pictures: Record<string, { before: string; after: string }>
  notes: Record<string, Note>
  theme: 'light' | 'dark'
}
