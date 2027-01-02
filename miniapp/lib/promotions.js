// Both clients use the same local frequency rules. No login or task data is involved.
export function createPromotions({ fetchConfig, preload, read, write, render, desktop = false }) {
  let visible = false, started = false, touched = false, generation = 0, timer, deadline, day
  const shown = { entry: null, home_top: null }
  let detail = null
  const key = slot => 'ctm.ads.' + slot
  function marked(slot) {
    try { return read(key(slot)) === day } catch { return false }
  }
  function mark(slot) {
    try { write(key(slot), day) } catch { /* Storage may be disabled. */ }
  }
  function update() {
    render({ promoEntry: shown.entry, promoTop: shown.home_top, promoDetail: shown[detail] || null })
  }
  function remove(slot) {
    if (detail === slot) detail = null
    shown[slot] = null
  }
  function file(ad) {
    return desktop && ad.desktop || ad.image
  }
  async function showSlot(slot, ad, first, id) {
    const current = shown[slot]
    const valid = ad && ad.title && ad.brand && /^[0-9a-f]{64}\.jpg$/.test(file(ad))
    if (current) {
      // Never replace a target under a finger. Retire the entire old card.
      if (!valid || current.identity !== JSON.stringify(ad)) remove(slot)
      return
    }
    if (!first || !valid || touched || marked(slot) || Date.now() >= deadline) return
    let timeout
    try {
      const src = await Promise.race([
        preload('/v1/promotions/images/' + file(ad)),
        new Promise(resolve => { timeout = setTimeout(() => resolve(null), deadline - Date.now()) }),
      ])
      if (!src || id !== generation || touched || Date.now() >= deadline || marked(slot)) return
      shown[slot] = { ...ad, src, identity: JSON.stringify(ad) }
      if (slot === 'entry') mark(slot)
      update()
    } catch { /* One failed image must not hide the other placement. */ }
    finally { clearTimeout(timeout) }
  }
  async function sync(first) {
    const id = ++generation
    clearTimeout(timer)
    try {
      const config = await fetchConfig()
      if (id !== generation) return
      if (!Number.isFinite(config.now)) throw new Error('invalid_response')
      day = String(Math.floor((config.now + 28800) / 86400))
      await Promise.all(['entry', 'home_top'].map(slot => {
        const ad = config[slot]
        return showSlot(slot, ad?.end && ad.end <= config.now ? null : ad, first, id)
      }))
      if (id !== generation) return
      const active = Object.values(shown).filter(Boolean)
      if (active.length) {
        const seconds = Math.min(20, ...active.map(ad => ad.end ? ad.end - config.now : 20))
        timer = setTimeout(() => sync(false), seconds * 1000)
      }
    } catch {
      if (id !== generation) return
      remove('entry')
      remove('home_top')
    }
    update()
  }
  return {
    show() {
      if (visible) return
      visible = true
      const first = !started
      started = true
      deadline = Date.now() + 600
      return sync(first)
    },
    hide() { visible = false; generation++; clearTimeout(timer) },
    touch() { touched = true },
    enter() { remove('entry'); detail = null; update() },
    dismiss() { mark('home_top'); remove('home_top'); update() },
    info(slot) {
      if (!shown[slot]?.detail) return
      detail = slot
      update()
    },
  }
}
