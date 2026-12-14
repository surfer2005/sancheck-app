'use strict'
// SANcheck – Lehrer-Oberfläche: Beamer, Auswertung, Fragen, frühere Umfragen, Einstellungen.
const FARBEN = ['--a1', '--a2', '--a3', '--a4', '--a5', '--a6']
const BUCHST = 'ABCDEF'
const $ = (id) => document.getElementById(id)
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e }
const farbe = (i) => `var(${FARBEN[i % FARBEN.length]})`
const prozent = (t, g) => (g ? Math.round(t / g * 100) : 0)

let Z = null                 // letzter Zustand vom Server
let ansicht = 'beamer'
let auswertungId = null      // angezeigte Auswertung
let zuletztAuswertungServer = null

async function api(methode, pfad, daten) {
  const r = await fetch(pfad, { method: methode, headers: daten !== undefined ? { 'Content-Type': 'application/json' } : {},
    body: daten !== undefined ? JSON.stringify(daten) : undefined, cache: 'no-store' })
  let d = null
  try { d = await r.json() } catch {}
  if (!r.ok) throw new Error((d && d.fehler) || 'Das hat nicht geklappt.')
  return d
}
function melde(id, text) { const m = $(id); m.textContent = text || ''; m.hidden = !text }

// ---------- Rückfrage (statt Browser-Dialog) ----------
function rueckfrage(text, { eingabe = null, ja = 'OK' } = {}) {
  return new Promise((fertig) => {
    const d = $('rueckfrage'), inp = $('rueckfrage-eingabe')
    $('rueckfrage-text').textContent = text
    $('rueckfrage-ja').textContent = ja
    inp.hidden = eingabe === null
    inp.value = eingabe || ''
    d.onclose = () => fertig(d.returnValue === 'ja' ? (eingabe === null ? true : inp.value.trim()) : null)
    d.returnValue = ''
    d.showModal()
    if (eingabe !== null) inp.focus()
  })
}

// ---------- Ansichten ----------
function zeigeAnsicht(name) {
  ansicht = name
  for (const s of document.querySelectorAll('.ansicht')) s.hidden = s.id !== 'v-' + name
  for (const b of document.querySelectorAll('.reiter button'))
    b.toggleAttribute('aria-current', b.dataset.ansicht === name)
  if (name === 'fragen') fragenLaden()
  if (name === 'sitzungen') sitzungenLaden()
  if (name === 'einstellungen') einstellungenLaden()
  if (name === 'beamer') beamer()
}
for (const b of document.querySelectorAll('.reiter button')) b.onclick = () => zeigeAnsicht(b.dataset.ansicht)

// ---------- Hell/Dunkel ----------
function thema(wert) {
  if (wert) document.documentElement.dataset.theme = wert; else delete document.documentElement.dataset.theme
}
try { thema(localStorage.getItem('sancheck_thema')) } catch {}
$('thema').onclick = () => {
  const dunkel = document.documentElement.dataset.theme ? document.documentElement.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches
  const neu = dunkel ? 'light' : 'dark'
  thema(neu); try { localStorage.setItem('sancheck_thema', neu) } catch {}
}

// ---------- Vollbild (Taste F / Esc) ----------
async function vollbild(an) {
  document.body.classList.toggle('vollbild', an)
  if (an && ansicht !== 'beamer') zeigeAnsicht('beamer')
  try {
    const d = await api('POST', '/api/lehrer/fenster', { aktion: 'vollbild', an })
    if (!d.gui) {   // im normalen Browser (ohne Mac-App)
      if (an && !document.fullscreenElement) document.documentElement.requestFullscreen?.().catch(() => {})
      if (!an && document.fullscreenElement) document.exitFullscreen?.().catch(() => {})
    }
  } catch {}
}
document.addEventListener('keydown', (e) => {
  const t = e.target
  if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)) return
  if ($('rueckfrage').open) return
  if ((e.key === 'f' || e.key === 'F') && !e.metaKey && !e.ctrlKey && !e.altKey) { e.preventDefault(); vollbild(!document.body.classList.contains('vollbild')) }
  else if (e.key === 'Escape' && document.body.classList.contains('vollbild')) { e.preventDefault(); vollbild(false) }
  else if (ansicht === 'beamer' && Z?.sitzung && !Z.beamer_qr) {
    if (e.key === 'ArrowRight' || e.key === 'PageDown') { e.preventDefault(); $('weiter').click() }
    if (e.key === 'ArrowLeft' || e.key === 'PageUp') { e.preventDefault(); $('zurueck').click() }
  }
})
document.addEventListener('fullscreenchange', () => { if (!document.fullscreenElement && document.body.classList.contains('vollbild')) document.body.classList.remove('vollbild') })

// ---------- Beamer ----------
function kennwortText(e) {
  return !e.kennwort ? 'offenes WLAN' : e.kennwort_zeigen ? 'Kennwort: ' + e.kennwort : 'Kennwort steht im QR-Code'
}
function beamer() {
  if (!Z) return
  const e = Z.einstellungen, s = Z.sitzung
  for (const [id, svg] of [['qr-wlan-gross', Z.qr_wlan], ['qr-wlan', Z.qr_wlan], ['qr-gross', Z.qr_url], ['qr', Z.qr_url]])
    if ($(id).dataset.inhalt !== svg) { $(id).innerHTML = svg; $(id).dataset.inhalt = svg }
  $('s-ssid').textContent = 'WLAN: ' + e.ssid
  $('b-ssid').textContent = e.ssid
  $('s-kennwort').textContent = $('b-kennwort').textContent = kennwortText(e)
  $('s-adresse').textContent = $('adresse').textContent = Z.adresse
  $('s-verbunden').textContent = Z.verbunden ? `${Z.verbunden} ${Z.verbunden === 1 ? 'Handy ist' : 'Handys sind'} verbunden.` : ''

  const start = !s || Z.beamer_qr
  $('startseite').hidden = !start
  $('fragenteil').hidden = start
  // Fragensatz-Auswahl nur vor dem Start
  $('satzwahl-zeile').hidden = !!s
  $('starten').hidden = !!s
  $('zur-frage').hidden = !s
  const sel = $('satzwahl'), wert = String(e.satz_id || '')
  const optionen = Z.saetze.map((x) => `${x.id}|${x.titel}|${x.anzahl}`).join('§')
  if (sel.dataset.optionen !== optionen) {
    sel.replaceChildren(...Z.saetze.map((x) => { const o = el('option', null, `${x.titel} (${x.anzahl} Fragen)`); o.value = x.id; return o }))
    sel.dataset.optionen = optionen
  }
  if (document.activeElement !== sel) sel.value = wert
  $('starten').disabled = !Z.saetze.length
  if (!s) return

  const f = s.frage, erg = s.ergebnis, n = erg.n
  $('frage-nr').textContent = `Frage ${f.nr || s.aktiv + 1} · ${s.aktiv + 1} von ${s.anzahl} · mehrere Antworten möglich`
  $('frage').textContent = f.text
  $('anzahl').textContent = n
  $('anzahl-text').textContent = `von ${s.teilnehmer} haben geantwortet`
  balken(s)
  const ez = $('ergebnis-zeile')
  ez.hidden = !(s.loesung && s.zeigen)
  ez.textContent = n ? `Alles richtig angekreuzt: ${erg.voll_richtig} von ${n}` : 'Noch keine Antworten.'
  $('zurueck').disabled = s.aktiv === 0
  $('weiter').disabled = s.aktiv === s.anzahl - 1
  $('zeigen').textContent = s.zeigen ? 'Ergebnis verbergen' : 'Ergebnis aufdecken'
  $('loesung').textContent = s.loesung ? 'Lösung verbergen' : 'Lösung zeigen'
  $('schliessen').textContent = s.offen ? 'Abstimmung schließen' : 'Abstimmung öffnen'
  $('status').textContent = s.offen ? 'Abstimmung offen' : 'Abstimmung geschlossen'
  $('status').classList.toggle('zu', !s.offen)
}

// Balken an Ort und Stelle aktualisieren, damit sie weich wachsen statt neu aufzubauen
function balken(s) {
  const b = $('balken'), f = s.frage, erg = s.ergebnis, n = erg.n
  const schluessel = `${s.id}/${s.aktiv}/${s.zeigen}/${s.loesung}`
  if (!s.zeigen) {
    if (b.dataset.schluessel !== schluessel) { b.replaceChildren(el('div', 'verdeckt')); b.dataset.schluessel = schluessel }
    b.firstChild.textContent = `Ergebnis verdeckt. ${n} ${n === 1 ? 'Antwort ist' : 'Antworten sind'} eingegangen.`
    return
  }
  if (b.dataset.schluessel !== schluessel) {
    b.replaceChildren()
    f.antworten.forEach((a, i) => {
      const richtig = f.richtig.includes(i)
      const z = el('div', 'zeile' + (s.loesung ? (richtig ? ' richtig' : ' falsch') : ''))
      const bu = el('div', 'buchst', BUCHST[i]); bu.style.background = farbe(i)
      const name = el('div', 'name', a)
      if (s.loesung && richtig) name.append(el('span', 'marke-richtig', '✓ richtig'))
      const spur = el('div', 'spur'), fu = el('div', 'fuell'); fu.style.background = farbe(i); spur.append(fu)
      const w = el('div', 'wert'); w.append(el('span'), el('small'))
      z.append(bu, name, w, spur); b.append(z)
    })
    b.dataset.schluessel = schluessel
  }
  ;[...b.children].forEach((z, i) => {
    const w = z.querySelector('.wert')
    w.firstChild.textContent = String(erg.zaehlung[i])
    w.lastChild.textContent = prozent(erg.zaehlung[i], n) + ' %'
    const fu = z.querySelector('.fuell')
    requestAnimationFrame(() => { fu.style.width = prozent(erg.zaehlung[i], n) + '%' })
  })
}

async function steuern(felder) {
  try { await api('POST', '/api/lehrer/steuern', felder); await zustandHolen() } catch (e) { melde('start-fehler', e.message) }
}
$('starten').onclick = async () => {
  melde('start-fehler', '')
  try { await api('POST', '/api/lehrer/starten', { satz_id: Number($('satzwahl').value) || null }); await zustandHolen() }
  catch (e) { melde('start-fehler', e.message) }
}
$('satzwahl').onchange = () => api('PUT', '/api/lehrer/einstellungen', { satz_id: Number($('satzwahl').value) }).catch((e) => melde('start-fehler', e.message))
$('zur-frage').onclick = () => steuern({ beamer_qr: false })
$('startseite-knopf').onclick = () => steuern({ beamer_qr: true })
$('zurueck').onclick = () => { if (Z?.sitzung && Z.sitzung.aktiv > 0) steuern({ aktiv: Z.sitzung.aktiv - 1 }) }
$('weiter').onclick = () => { if (Z?.sitzung && Z.sitzung.aktiv < Z.sitzung.anzahl - 1) steuern({ aktiv: Z.sitzung.aktiv + 1 }) }
$('zeigen').onclick = () => Z?.sitzung && steuern({ zeigen: !Z.sitzung.zeigen })
$('loesung').onclick = () => Z?.sitzung && steuern({ loesung: !Z.sitzung.loesung })
$('schliessen').onclick = () => Z?.sitzung && steuern({ offen: !Z.sitzung.offen })
$('beenden').onclick = async () => {
  if (!(await rueckfrage('Umfrage beenden? Die einzelnen Stimmen werden gelöscht, gespeichert bleiben nur die Zählungen je Antwort.', { ja: 'Umfrage beenden' }))) return
  try { const d = await api('POST', '/api/lehrer/beenden'); vollbild(false); await zustandHolen(); auswertungZeigen(d.sitzung) }
  catch (e) { melde('start-fehler', e.message) }
}

// ---------- Auswertung / Druckblatt ----------
let aktuelleAuswertung = null
async function auswertungZeigen(id) {
  auswertungId = id
  try { aktuelleAuswertung = await api('GET', '/api/lehrer/sitzungen/' + id) } catch (e) { aktuelleAuswertung = null; melde('ausw-meldung', e.message) }
  zeigeAnsicht('auswertung')
  druckblatt()
}
function datumText(iso) {
  if (!iso) return ''
  const d = new Date(iso)
  return d.toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric' }) + ', ' + d.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' }) + ' Uhr'
}
function druckblatt() {
  const b = $('blatt'); b.replaceChildren()
  const a = aktuelleAuswertung
  if (!a) return
  const alle = $('a-alle').checked
  b.append(el('h3', null, `${a.sitzung.titel} — Auswertung`))
  const meta = el('div', 'meta')
  meta.append(el('span', null, datumText(a.sitzung.gestartet)), el('span', null, 'anonym, ohne Namen'))
  if (Z) meta.append(el('span', null, 'WLAN: ' + Z.einstellungen.ssid))
  b.append(meta)
  const g = el('div', 'gesamt'), G = a.gesamt
  const kz = (wert, text) => { const d = el('div'); d.append(el('b', null, wert), el('span', null, text)); return d }
  g.append(kz(String(G.teilnehmer), 'Teilnehmer (höchstens je Frage)'), kz(`${G.beantwortet} von ${G.fragen}`, 'Fragen beantwortet'),
    kz(G.anteil_richtig == null ? '–' : G.anteil_richtig + ' %', 'der Antworten vollständig richtig'))
  b.append(g)
  const liste = a.fragen.map((f, i) => ({ f, e: a.ergebnisse[i] })).filter((x) => alle || x.e.n)
  if (!liste.length) b.append(el('p', 'leer', 'Keine Antworten in dieser Umfrage.'))
  for (const { f, e } of liste) {
    const d = el('div', 'bf')
    d.append(el('h4', null, `${f.nr ? f.nr + '  ' : ''}${f.text}`))
    d.append(el('div', 'zahl', e.n ? `${e.n} Antworten · vollständig richtig: ${e.voll_richtig} (${prozent(e.voll_richtig, e.n)} %)` : 'keine Antworten'))
    const t = el('table')
    f.antworten.forEach((txt, k) => {
      const ok = f.richtig.includes(k)
      const tr = el('tr', ok ? 'ok' : '')
      const td = el('td'); td.append(document.createTextNode(`${BUCHST[k]}  ${txt} `)); if (ok) td.append(el('span', 'okm', '✓ richtig'))
      tr.append(td, el('td', 'n', `${e.zaehlung[k]} · ${prozent(e.zaehlung[k], e.n)} %`)); t.append(tr)
    })
    d.append(t); b.append(d)
  }
}
$('a-alle').onchange = druckblatt
function pdfName() {
  const a = aktuelleAuswertung
  const tag = (a?.sitzung.gestartet || new Date().toISOString()).slice(0, 10)
  return `SANcheck-Auswertung-${tag}.pdf`
}
$('drucken').onclick = async () => {
  melde('ausw-meldung', '')
  try { const d = await api('POST', '/api/lehrer/fenster', { aktion: 'drucken' }); if (!d.gui) window.print() } catch (e) { melde('ausw-meldung', e.message) }
}
$('pdf').onclick = async () => {
  melde('ausw-meldung', '')
  try {
    const d = await api('POST', '/api/lehrer/fenster', { aktion: 'pdf', name: pdfName() })
    if (!d.gui) { melde('ausw-meldung', 'Im Browser: im Druckdialog „Als PDF speichern“ wählen.'); window.print() }
  } catch (e) { melde('ausw-meldung', e.message) }
}
$('neue-umfrage').onclick = async () => {
  if (Z?.auswertung_id) await api('POST', '/api/lehrer/neu').catch(() => {})
  await zustandHolen(); zeigeAnsicht('beamer')
}

// ---------- Frühere Umfragen ----------
async function sitzungenLaden() {
  let liste = []
  try { liste = await api('GET', '/api/lehrer/sitzungen') } catch {}
  const tb = $('s-liste'); tb.replaceChildren()
  $('s-leer').hidden = liste.length > 0
  for (const s of liste) {
    const tr = el('tr')
    tr.append(el('td', null, datumText(s.gestartet)), el('td', null, s.titel), el('td', null, String(s.teilnehmer)),
      el('td', null, `${s.beantwortet} von ${s.fragen}`), el('td', null, s.anteil_richtig == null ? '–' : s.anteil_richtig + ' %'))
    const td = el('td'), r = el('div', 'knopfreihe')
    const zeig = el('button', null, 'Auswertung'); zeig.onclick = () => auswertungZeigen(s.id)
    const weg = el('button', 'gefahr', 'Löschen')
    weg.onclick = async () => {
      if (!(await rueckfrage(`Auswertung „${s.titel}“ vom ${datumText(s.gestartet)} löschen?`, { ja: 'Löschen' }))) return
      try { await api('DELETE', '/api/lehrer/sitzungen/' + s.id); sitzungenLaden() } catch (e) { alert(e.message) }
    }
    r.append(zeig, weg); td.append(r); tr.append(td); tb.append(tr)
  }
}

// ---------- Fragen ----------
let satz = null, bearbeiteId = null
function satzId() { return Number($('f-satz').value) || null }
async function fragenLaden(waehle) {
  melde('f-meldung', '')
  const saetze = await api('GET', '/api/lehrer/zustand').then((z) => z.saetze).catch(() => [])
  const sel = $('f-satz'), vorher = waehle || satzId() || Z?.einstellungen.satz_id
  sel.replaceChildren(...saetze.map((x) => { const o = el('option', null, `${x.titel} (${x.anzahl})`); o.value = x.id; return o }))
  if (vorher && saetze.some((x) => x.id === vorher)) sel.value = String(vorher)
  for (const id of ['f-satz-umbenennen', 'f-export', 'f-satz-loeschen', 'f-speichern', 'f-mehr']) $(id).disabled = !saetze.length
  if (!saetze.length) { satz = null; $('f-liste').replaceChildren(); $('f-satz-info').textContent = 'Noch kein Fragensatz. Lege einen an oder importiere eine JSON-Datei.'; return }
  satz = await api('GET', '/api/lehrer/saetze/' + satzId())
  liste()
}
function liste() {
  const l = $('f-liste'); l.replaceChildren()
  const benutzt = Z?.einstellungen.satz_id === satz.id
  $('f-satz-info').textContent = `${satz.fragen.length} Fragen${benutzt ? ' · wird für die nächste Umfrage verwendet' : ''}. Mehrere Antworten können richtig sein.`
  satz.fragen.forEach((f, i) => {
    const li = el('li', f.id === bearbeiteId ? 'aktiv' : '')
    const t = el('div'); t.append(el('div', null, f.text), el('div', 'aw', `${f.antworten.length} Antworten, richtig: ${f.richtig.map((k) => BUCHST[k]).join(', ')}`))
    const r = el('div', 'knopfreihe')
    const hoch = el('button', null, '↑'); hoch.title = 'nach oben'; hoch.setAttribute('aria-label', 'Frage nach oben'); hoch.disabled = i === 0
    hoch.onclick = () => verschieben(f.id, -1)
    const runter = el('button', null, '↓'); runter.title = 'nach unten'; runter.setAttribute('aria-label', 'Frage nach unten'); runter.disabled = i === satz.fragen.length - 1
    runter.onclick = () => verschieben(f.id, 1)
    const bearb = el('button', null, 'Bearbeiten'); bearb.onclick = () => formular(f)
    const weg = el('button', 'gefahr', 'Löschen')
    weg.onclick = async () => {
      if (!(await rueckfrage(`Frage „${f.text}“ löschen?`, { ja: 'Löschen' }))) return
      await api('DELETE', '/api/lehrer/fragen/' + f.id).catch((e) => melde('f-meldung', e.message))
      if (bearbeiteId === f.id) formular(null)
      fragenLaden()
    }
    r.append(hoch, runter, bearb, weg)
    li.append(el('span', 'nr', f.nr || String(i + 1)), t, r); l.append(li)
  })
}
async function verschieben(id, richtung) {
  await api('POST', `/api/lehrer/fragen/${id}/verschieben`, { richtung }).catch((e) => melde('f-meldung', e.message))
  satz = await api('GET', '/api/lehrer/saetze/' + satz.id); liste()
}
$('f-satz').onchange = () => { formular(null); fragenLaden() }
$('f-satz-neu').onclick = async () => {
  const titel = await rueckfrage('Name des neuen Fragensatzes:', { eingabe: '', ja: 'Anlegen' })
  if (!titel) return
  try { const d = await api('POST', '/api/lehrer/saetze', { titel }); fragenLaden(d.id) } catch (e) { melde('f-meldung', e.message) }
}
$('f-satz-umbenennen').onclick = async () => {
  if (!satz) return
  const titel = await rueckfrage('Neuer Name des Fragensatzes:', { eingabe: satz.titel, ja: 'Umbenennen' })
  if (!titel) return
  try { await api('PUT', '/api/lehrer/saetze/' + satz.id, { titel }); fragenLaden(satz.id) } catch (e) { melde('f-meldung', e.message) }
}
$('f-satz-loeschen').onclick = async () => {
  if (!satz) return
  if (!(await rueckfrage(`Fragensatz „${satz.titel}“ mit ${satz.fragen.length} Fragen löschen? Frühere Auswertungen bleiben erhalten.`, { ja: 'Löschen' }))) return
  try { await api('DELETE', '/api/lehrer/saetze/' + satz.id); formular(null); fragenLaden() } catch (e) { melde('f-meldung', e.message) }
}
$('f-export').onclick = () => { if (satz) location.href = `/api/lehrer/saetze/${satz.id}/export` }
$('f-import').onclick = () => $('f-import-datei').click()
$('f-import-datei').onchange = async () => {
  const datei = $('f-import-datei').files[0]
  $('f-import-datei').value = ''
  if (!datei) return
  try {
    const daten = JSON.parse(await datei.text())
    const vorschlag = (daten && !Array.isArray(daten) && daten.titel) || datei.name.replace(/\.json$/i, '')
    const titel = await rueckfrage('Die Fragen kommen in einen neuen Fragensatz. Name:', { eingabe: vorschlag, ja: 'Importieren' })
    if (!titel) return
    const d = await api('POST', '/api/lehrer/import', { daten, titel })
    fragenLaden(d.id)
  } catch (e) { melde('f-meldung', e instanceof SyntaxError ? 'Die Datei ist keine gültige JSON-Datei.' : e.message) }
}

// Formular: neue Frage oder bearbeiten
function antwortFeld(text = '', richtig = false) {
  const box = $('f-antworten')
  if (box.children.length >= 6) return
  const z = el('div', 'aw-feld')
  const b = el('span', 'b')
  const i = el('input'); i.maxLength = 240; i.value = text
  const lab = el('label'); const c = el('input'); c.type = 'checkbox'; c.checked = richtig
  lab.append(c, document.createTextNode('richtig'))
  const weg = el('button', null, '✕'); weg.type = 'button'; weg.title = 'Antwort entfernen'; weg.setAttribute('aria-label', 'Antwort entfernen')
  weg.onclick = () => { if (box.children.length > 2) { z.remove(); buchstaben() } }
  z.append(b, i, lab, weg); box.append(z)
  buchstaben()
}
function buchstaben() {
  const box = $('f-antworten')
  ;[...box.children].forEach((z, k) => { z.querySelector('.b').textContent = BUCHST[k]; z.querySelector('input:not([type])').placeholder = 'Antwort ' + BUCHST[k] })
  $('f-mehr').disabled = box.children.length >= 6
}
function formular(f) {
  bearbeiteId = f ? f.id : null
  $('f-form-titel').textContent = f ? 'Frage bearbeiten' : 'Neue Frage'
  $('f-speichern').textContent = f ? 'Änderung speichern' : 'Frage hinzufügen'
  $('f-abbrechen').hidden = !f
  $('f-nr').value = f ? f.nr : ''
  $('f-text').value = f ? f.text : ''
  $('f-antworten').replaceChildren()
  if (f) f.antworten.forEach((a, k) => antwortFeld(a, f.richtig.includes(k)))
  else for (let k = 0; k < 3; k++) antwortFeld()
  melde('f-fehler', '')
  if (satz) liste()
  if (f) $('f-form').scrollIntoView({ behavior: 'smooth', block: 'start' })
}
$('f-mehr').onclick = () => antwortFeld()
$('f-abbrechen').onclick = () => formular(null)
$('f-form').addEventListener('submit', async (e) => {
  e.preventDefault()
  if (!satz) return
  const felder = [...$('f-antworten').children].map((z) => ({ t: z.querySelector('input:not([type])').value.trim(), r: z.querySelector('input[type=checkbox]').checked })).filter((x) => x.t)
  const text = $('f-text').value.trim()
  if (!text) return melde('f-fehler', 'Bitte eine Frage eingeben.')
  if (felder.length < 2) return melde('f-fehler', 'Bitte mindestens zwei Antworten eingeben.')
  if (!felder.some((x) => x.r)) return melde('f-fehler', 'Bitte mindestens eine Antwort als richtig ankreuzen.')
  const frage = { nr: $('f-nr').value.trim(), text, antworten: felder.map((x) => x.t), richtig: felder.flatMap((x, k) => (x.r ? [k] : [])) }
  try {
    if (bearbeiteId) await api('PUT', `/api/lehrer/saetze/${satz.id}/fragen/${bearbeiteId}`, frage)
    else await api('POST', `/api/lehrer/saetze/${satz.id}/fragen`, frage)
    formular(null); fragenLaden(satz.id)
  } catch (err) { melde('f-fehler', err.message) }
})
formular(null)

// ---------- Einstellungen ----------
async function adressenFuellen(gewaehlt) {
  let liste = []
  try { liste = await api('GET', '/api/lehrer/adressen') } catch {}
  const sel = $('e-ip')
  const auto = el('option', null, `Automatisch${liste[0] ? ' (jetzt ' + liste[0].ip + ')' : ''}`); auto.value = 'auto'
  const opts = [auto, ...liste.map((a) => { const o = el('option', null, a.ip + (a.schnittstelle ? ` (${a.schnittstelle})` : '')); o.value = a.ip; return o })]
  if (gewaehlt && gewaehlt !== 'auto' && !liste.some((a) => a.ip === gewaehlt)) { const o = el('option', null, gewaehlt + ' (gerade nicht vorhanden)'); o.value = gewaehlt; opts.push(o) }
  sel.replaceChildren(...opts)
  sel.value = gewaehlt || 'auto'
}
async function einstellungenLaden() {
  melde('e-fehler', ''); $('e-ok').hidden = true
  const e = await api('GET', '/api/lehrer/einstellungen')
  $('e-ssid').value = e.ssid; $('e-kennwort').value = e.kennwort; $('e-zeigen').checked = e.kennwort_zeigen; $('e-port').value = e.port
  await adressenFuellen(e.ip)
  $('e-version').textContent = Z ? `SANcheck ${Z.version} · Webserver läuft auf Port ${Z.port_laeuft}` : ''
}
$('e-neu-suchen').onclick = () => adressenFuellen($('e-ip').value)
$('einst').addEventListener('submit', async (ev) => {
  ev.preventDefault()
  melde('e-fehler', ''); $('e-ok').hidden = true
  const kw = $('e-kennwort').value
  if (kw && (kw.length < 8 || kw.length > 63)) return melde('e-fehler', 'Das WLAN-Kennwort braucht 8 bis 63 Zeichen.')
  try {
    const d = await api('PUT', '/api/lehrer/einstellungen', { ssid: $('e-ssid').value, kennwort: kw, kennwort_zeigen: $('e-zeigen').checked, port: $('e-port').value, ip: $('e-ip').value })
    $('e-ok').textContent = d.neustart ? 'Gespeichert. Der neue Port gilt nach dem nächsten Start der App.' : 'Gespeichert. Die QR-Codes am Beamer sind aktualisiert.'
    $('e-ok').hidden = false
    zustandHolen()
  } catch (err) { melde('e-fehler', err.message) }
})

// ---------- Live-Stand vom Server ----------
function uebernehmen(z) {
  Z = z
  if (z.auswertung_id && z.auswertung_id !== zuletztAuswertungServer) {
    zuletztAuswertungServer = z.auswertung_id
    if (auswertungId !== z.auswertung_id) auswertungZeigen(z.auswertung_id)
  } else if (!z.auswertung_id) zuletztAuswertungServer = null
  if (ansicht === 'beamer') beamer()
}
async function zustandHolen() {
  try { uebernehmen(await api('GET', '/api/lehrer/zustand')) } catch {}
}
let quelle = null, zuletztEreignis = 0
function ereignisse() {
  if (!window.EventSource) return
  quelle = new EventSource('/api/lehrer/ereignisse')
  quelle.addEventListener('zustand', (e) => { zuletztEreignis = Date.now(); try { uebernehmen(JSON.parse(e.data)) } catch {} })
  quelle.addEventListener('lebt', () => { zuletztEreignis = Date.now() })
}
setInterval(() => { if (!quelle || quelle.readyState !== 1 || Date.now() - zuletztEreignis > 35000) zustandHolen() }, 2000)
zustandHolen().then(() => { if (Z && !Z.saetze.length) zeigeAnsicht('fragen') })
ereignisse()
