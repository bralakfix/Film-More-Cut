// Mide los shaders de la vista previa (efectos, transiciones, máscaras) frente a la salida de FFmpeg.
// Se ejecuta en la página del editor (servidor de desarrollo) con el servidor de scripts/parity_prep.py activo:
// copia este archivo en la consola o pásalo a la herramienta de JavaScript del navegador integrado.
(async () => {
  const base = 'http://127.0.0.1:8899/'
  const fx = await import('/src/render/effectGL.ts')
  const { pluginStore } = await import('/src/render/pluginStore.ts')
  await pluginStore.load(true)
  const manifest = await (await fetch(base + 'manifest.json')).json()
  const W = 640
  const H = 360
  const load = (name) =>
    new Promise((res, rej) => {
      const i = new Image()
      i.crossOrigin = 'anonymous'
      i.onload = () => res(i)
      i.onerror = () => rej(new Error('no se pudo cargar ' + name))
      i.src = base + name + '?' + Math.random()
    })
  const shaderOf = async (id) => {
    for (let k = 0; k < 100; k++) {
      const s = pluginStore.shader(id)
      if (s !== null) return s
      await new Promise((r) => setTimeout(r, 30))
    }
    throw new Error('sin shader ' + id)
  }
  const grab = (src, over) => {
    const c = document.createElement('canvas')
    c.width = W
    c.height = H
    const x = c.getContext('2d', { willReadFrequently: true })
    if (over) {
      x.fillStyle = '#000'
      x.fillRect(0, 0, W, H)
    }
    x.drawImage(src, 0, 0, W, H)
    return x.getImageData(0, 0, W, H).data
  }
  const stats = (a, b, channels = 3) => {
    let sum = 0
    let max = 0
    let over8 = 0
    const n = W * H
    for (let i = 0; i < n; i++) {
      let d = 0
      for (let c = 0; c < channels; c++) d = Math.max(d, Math.abs(a[i * 4 + c] - b[i * 4 + c]))
      let m = 0
      for (let c = 0; c < channels; c++) m += Math.abs(a[i * 4 + c] - b[i * 4 + c])
      sum += m / channels
      if (d > max) max = d
      if (d > 8) over8++
    }
    return { mean: +(sum / n).toFixed(2), max, over8_pct: +((100 * over8) / n).toFixed(2) }
  }
  const A = await load('A.png')
  const B = await load('B.png')
  const out = { effects: {}, transitions: {}, masks: {} }

  const chain = new fx.EffectChain()
  for (const e of manifest.effects) {
    const info = pluginStore.get(e.id)
    const src = await load(e.source)
    const alpha = info.alpha
    const ok = chain.draw(src, [{ id: e.id, shader: await shaderOf(e.id), schema: info.config_schema, params: e.params }], null, [W, H])
    const got = grab(chain.canvas, alpha)
    const ref = grab(await load('fx_' + e.name + '.png'), false)
    out.effects[e.name] = { ok, preview: e.preview, ...stats(got, ref) }
  }

  const tr = new fx.TransitionRenderer()
  for (const t of manifest.transitions) {
    const info = pluginStore.get(t.id)
    const shader = await shaderOf(t.id)
    const rows = []
    for (let i = 0; i < t.frames.length; i++) {
      tr.draw(A, B, t.progress[i], { id: t.id, shader, schema: info.config_schema ?? {}, params: {} }, [W, H])
      const got = grab(tr.canvas, false)
      const ref = grab(await load(`tr_${t.name}_${t.frames[i]}.png`), false)
      rows.push(stats(got, ref))
    }
    out.transitions[t.name] = {
      preview: t.preview,
      mean: +(rows.reduce((s, r) => s + r.mean, 0) / rows.length).toFixed(2),
      max: Math.max(...rows.map((r) => r.max)),
      over8_pct: +Math.max(...rows.map((r) => r.over8_pct)).toFixed(2),
    }
  }

  for (const m of manifest.masks) {
    chain.draw(A, [], m.mask, [W, H])
    const got = grab(chain.canvas, false)
    const ref = grab(await load(`mask_${m.index}.png`), false)
    // La máscara de FFmpeg es la opacidad en gris; la del shader, el canal alfa del lienzo.
    const c = document.createElement('canvas')
    c.width = W
    c.height = H
    const x = c.getContext('2d', { willReadFrequently: true })
    x.drawImage(chain.canvas, 0, 0)
    const a = x.getImageData(0, 0, W, H).data
    let sum = 0
    let max = 0
    for (let i = 0; i < W * H; i++) {
      const d = Math.abs(a[i * 4 + 3] - ref[i * 4])
      sum += d
      if (d > max) max = d
    }
    out.masks[m.index] = { mean_alpha_diff: +(sum / (W * H)).toFixed(3), max: max, rgb_untouched: stats(got, grab(A, false)).mean }
  }
  return out
})()
