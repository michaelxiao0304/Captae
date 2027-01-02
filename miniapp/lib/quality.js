// Both clients submit one label for the selection. An empty value asks the
// worker to pick the best stream independently for each video.
/**
 * @param {{qualities?: {label: string}[], entries?: {n: number, kind: string, qualities?: string[]}[]}} job
 * @param {number[]} selected
 * @param {string} automatic
 */
export function qualityOptions(job, selected, automatic) {
  const available = (job.qualities || []).map(q => q.label).filter(label => /^[1-9][0-9]{1,4}p$/.test(label))
    .sort((a, b) => parseInt(b, 10) - parseInt(a, 10))
  const videos = (job.entries || []).filter(e => e.kind === 'video' && selected.includes(e.n))
  const perClip = videos.map(e => available.filter(q => !e.qualities || e.qualities.includes(q)))
  const common = available.filter(q => perClip.every(choices => choices.includes(q)))
  const options = common.map(label => ({ value: label, label }))
  const auto = { label: automatic, value: '' }
  if (!common.length || perClip.some(choices => choices[0] !== common[0])) return [auto, ...options]
  return options.length > 1 ? [...options, auto] : options
}
