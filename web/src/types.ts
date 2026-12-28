export type MediaKind = 'image' | 'video'
export type Entry = { n: number; kind: MediaKind; title?: string; preview?: string; qualities?: string[] }
export type MediaFile = { entry: number; kind: MediaKind; name: string; mime: string }
export type ImageFile = { file: MediaFile; index: number }
export type Job = {
  progress?: { stage: 'previews' | 'transfer' | 'convert'; done: number; total: number; bytes?: number; size?: number }
  id: string; state: string; title?: string; error?: string;
  entries?: Entry[]; files: MediaFile[]; qualities?: { label: string }[];
  downloadEntries?: number[]; downloadErrors?: Record<number, string>
}
export type Billing = { enabled: boolean }
export type Modal = { kind: 'quality'; job: Job; entries: number[] }
  | { kind: 'single'; job: Job; index: number }
  | { kind: 'images'; job: Job; images: ImageFile[]; missing?: boolean }
