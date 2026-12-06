// The lens filters for the glass controls. Each builds its displacement map from
// the element's own edges (a white flood blurred so it falls off at the border, differentiated into x/y slopes), so
// one filter fits any capsule or panel; it samples inward, so the rim magnifies what's under it. The larger lenses
// split the channels slightly. app.css uses them in backdrop-filter, Chromium only (others keep the plain frost).
const lens = (id, sd, k, scale, disperse) => {
  const shift = (s, res) => `<feDisplacementMap in="SourceGraphic" in2="map" scale="${s}" xChannelSelector="R" yChannelSelector="G"${res ? ` result="${res}"` : ''}/>`
  const out = disperse
    ? shift(scale, 'dr') + shift(Math.round(scale * 1.07), 'dg') + shift(Math.round(scale * 1.14), 'db') +
      '<feColorMatrix in="dr" values="1 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 1 0" result="cr"/>' +
      '<feColorMatrix in="dg" values="0 0 0 0 0  0 1 0 0 0  0 0 0 0 0  0 0 0 1 0" result="cg"/>' +
      '<feColorMatrix in="db" values="0 0 0 0 0  0 0 0 0 0  0 0 1 0 0  0 0 0 1 0" result="cb"/>' +
      '<feComposite in="cr" in2="cg" operator="arithmetic" k2="1" k3="1" result="crg"/>' +
      '<feComposite in="crg" in2="cb" operator="arithmetic" k2="1" k3="1"/>'
    : shift(scale)
  return `<filter id="${id}" x="0" y="0" width="1" height="1" color-interpolation-filters="sRGB">` +
    '<feFlood flood-color="#fff" result="box"/>' +
    `<feGaussianBlur in="box" stdDeviation="${sd}" result="soft"/>` +
    '<feColorMatrix in="soft" values="0 0 0 1 0  0 0 0 1 0  0 0 0 0 0  0 0 0 0 1" result="h"/>' +
    `<feConvolveMatrix in="h" order="5 1" kernelMatrix="-${k} 0 0 0 ${k}" divisor="1" bias="0.5" preserveAlpha="true" result="dx"/>` +
    `<feConvolveMatrix in="h" order="1 5" kernelMatrix="-${k} 0 0 0 ${k}" divisor="1" bias="0.5" preserveAlpha="true" result="dy"/>` +
    '<feColorMatrix in="dx" values="1 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 0 1" result="rx"/>' +
    '<feColorMatrix in="dy" values="0 0 0 0 0  0 1 0 0 0  0 0 0 0 0  0 0 0 0 1" result="gy"/>' +
    '<feComposite in="rx" in2="gy" operator="arithmetic" k2="1" k3="1" result="m0"/>' +
    '<feGaussianBlur in="m0" stdDeviation="1.5" edgeMode="duplicate" result="map"/>' +
    out + '</filter>'
}

document.body.insertAdjacentHTML('afterbegin', '<svg class="lg-defs" width="0" height="0" aria-hidden="true" focusable="false"><defs>' +
  lens('lg-lens-s', 4, 1.3, -30, false) + lens('lg-lens', 6, 2, -46, true) + lens('lg-lens-l', 9, 2.4, -56, true) + '</defs></svg>')
