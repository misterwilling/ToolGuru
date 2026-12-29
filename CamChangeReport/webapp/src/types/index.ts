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

export interface Line {
  id: string
  label: string
  before: string
  after: string
}

export interface Entry {
  id: string
  title: string
  kind: 'changed' | 'added' | 'removed'
  detail: string
  changes: Line[]
  follows: Line[]
}

export interface Section {
  id: string
  kind: 'setup' | 'tools' | 'cad'
  title: string
  entries: Entry[]
}

export interface Repeated extends Line {
  operations: string[]
}

export interface Comparison {
  job: string
  before: ProgramFile
  after: ProgramFile
  warnings: string[]
  repeated: Repeated[]
  sections: Section[]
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
  pictures: number
  notes: Record<string, Note>
  theme: 'light' | 'dark'
}
