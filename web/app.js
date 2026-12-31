// Observatório da Ilha de Upaon-Açu: manguezais, calor e verde a partir de dados abertos.
const mapa = L.map('mapa').setView([-2.55, -44.25], 11);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
  maxZoom: 19,
  attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> · Landsat (USGS/NASA) · IBGE 2022',
}).addTo(mapa);

const $ = (id) => document.getElementById(id);
const fmt = (n, c = 0) => (n === null || n === undefined || Number.isNaN(n) ? '—' : Number(n).toLocaleString('pt-BR', { maximumFractionDigits: c, minimumFractionDigits: c }).replace(/^-/, '−'));
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const sinal = (n, c = 1) => (n > 0 && fmt(n, c) !== fmt(0, c) ? '+' : '') + fmt(n, c);

let D = {}; // dados carregados
let tema = 'manguezal';
let overlay = null;
let orlaTr = null, orlaLn = null, zonasLyr = null;
const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez'];
const COR_ORLA = { erosao_forte: '#b2182b', erosao: '#ef8a62', estavel: '#bdbdbd', acrescimo: '#67a9cf', acrescimo_forte: '#2166ac' };
const ROT_ORLA = { erosao_forte: 'Recuo forte (≤ −2 m/ano)', erosao: 'Recuo (−2 a −0,5)', estavel: 'Estável', acrescimo: 'Avanço (0,5 a 2)', acrescimo_forte: 'Avanço forte (≥ 2 m/ano)' };
let camadaBairros = null;
let selecionada = null;
const porNome = new Map();

const ESTILO_BASE = { color: '#1f7a6d', weight: 1, fillOpacity: 0, opacity: 0.55 };
const munDe = (nome) => (D.indB[nome] || {}).municipio || '';
const ESTILO_SEL = { color: '#1d2a2e', weight: 3, opacity: 1 };

// escala divergente para anomalia de calor por bairro (°C)
const DIVERGENTE = ['#2166ac', '#67a9cf', '#d1e5f0', '#f7f7f7', '#fddbc7', '#ef8a62', '#b2182b'];
function corAnomalia(v) {
  if (v === null || v === undefined) return '#cccccc';
  const lim = [-5, -3, -1, 1, 3, 5];
  let i = 0;
  while (i < lim.length && v > lim[i]) i++;
  return DIVERGENTE[i];
}

function estiloBairro(f) {
  if (tema === 'calor' && document.querySelector('input[name="c-camada"]:checked').value === 'bairros') {
    const ind = D.indB[f.properties.bairro] || {};
    return { color: '#ffffff', weight: 0.8, opacity: 1, fillColor: corAnomalia(ind.lst_anomalia), fillOpacity: 0.72 };
  }
  return ESTILO_BASE;
}

function mostrarOverlay(chave) {
  if (overlay) { mapa.removeLayer(overlay); overlay = null; }
  const c = D.tem.camadas[chave];
  if (!c) return;
  overlay = L.imageOverlay(`camadas/${chave}.png`, c.bounds, { opacity: 1, interactive: false }).addTo(mapa);
  if (camadaBairros) camadaBairros.bringToFront();
}

function legenda(el, c) {
  if (!c) { el.innerHTML = ''; return; }
  if (c.legenda) {
    el.innerHTML = c.legenda.map(([cor, t]) => `<span class="item"><span class="cor" style="background:${cor}"></span>${esc(t)}</span>`).join('');
  } else if (c.legenda_continua) {
    const l = c.legenda_continua;
    const casas = l.unidade === 'NDVI' ? 2 : (Number.isInteger(l.min) && Number.isInteger(l.max) ? 0 : 1);
    el.innerHTML = `<div class="rampa"><div class="faixa" style="background:linear-gradient(90deg,${l.cores.join(',')})"></div>
      <div class="ext"><span>${fmt(l.min, casas)} ${esc(l.unidade)}</span><span>${fmt(l.max, casas)} ${esc(l.unidade)}</span></div></div>`;
  }
}

function atualizarCamada() {
  if (tema === 'manguezal') {
    const v = document.querySelector('input[name="m-camada"]:checked').value;
    const anos = D.tem.anos;
    const chave = v === 'inicio' ? `manguezal_${anos[0]}` : v === 'fim' ? `manguezal_${anos.at(-1)}` : v;
    mostrarOverlay(chave);
    legenda($('m-legenda'), D.tem.camadas[chave]);
  } else if (tema === 'calor') {
    const v = document.querySelector('input[name="c-camada"]:checked').value;
    if (v === 'bairros') {
      mostrarOverlay(null);
      $('c-legenda').innerHTML = `<div class="rampa"><div class="faixa" style="background:linear-gradient(90deg,${DIVERGENTE.join(',')})"></div>
        <div class="ext"><span>−6 °C ou menos</span><span>mediana da ilha</span><span>+6 °C ou mais</span></div></div>`;
    } else {
      mostrarOverlay(v);
      legenda($('c-legenda'), D.tem.camadas[v]);
    }
  } else if (tema === 'urbano') {
    mostrarOverlay('urbano');
    legenda($('u-legenda'), D.tem.camadas.urbano);
  } else if (tema === 'orla') {
    mostrarOverlay(null);
    $('o-legenda').innerHTML = Object.keys(COR_ORLA).map((k) => `<span class="item"><span class="cor" style="background:${COR_ORLA[k]}"></span>${ROT_ORLA[k]}</span>`).join('')
      + (D.tem.orla ? `<span class="item"><span class="cor" style="background:#6a3d9a;height:3px"></span>Costa em ${D.tem.orla.epocas[0].pasta}</span><span class="item"><span class="cor" style="background:#111;height:3px"></span>Costa em ${D.tem.orla.epocas.at(-1).pasta}</span>` : '');
  } else if (tema === 'baias') {
    const v = document.querySelector('input[name="t-camada"]:checked').value;
    mostrarOverlay(v);
    legenda($('t-legenda'), D.tem.camadas[v]);
  } else {
    mostrarOverlay(null);
  }
  desenharOrla();
  desenharZonas();
  if (camadaBairros) camadaBairros.setStyle(estiloBairro);
  if (selecionada) selecionada.setStyle(ESTILO_SEL);
}

function trocarTema(t) {
  tema = t;
  document.querySelectorAll('.abas button').forEach((b) => b.setAttribute('aria-selected', String(b.dataset.tema === t)));
  document.querySelectorAll('section.tema').forEach((s) => { s.hidden = s.dataset.tema !== t; });
  atualizarCamada();
}

function infoBairro(nome) {
  if (tema === 'baias') return;
  const i = D.indB[nome] || {};
  const fim = D.tem.anos.at(-1);
  if (tema === 'manguezal') {
    $('info-m').innerHTML = `<h3>${esc(nome)}</h3><p class="mun">${esc(munDe(nome))}</p><dl>
      <dt>Manguezal em ${fim}</dt><dd>${fmt(i[`mangue_${fim}_ha`], 1)} ha</dd>
      <dt>Perda desde ${D.tem.anos[0]}</dt><dd>${fmt(i.perda_mangue_ha, 1)} ha</dd>
      <dt>População</dt><dd>${fmt(i.pop)}</dd></dl>`;
  } else if (tema === 'urbano') {
    const U = D.tem.urbano;
    $('info-u').innerHTML = `<h3>${esc(nome)}</h3><p class="mun">${esc(munDe(nome))}</p><dl>
      <dt>Construído em ${U.anos[0]}</dt><dd>${fmt(i.urb_ini_ha, 1)} ha (${fmt(i.urb_ini_pct, 0)}% da área)</dd>
      <dt>Construído em ${U.anos.at(-1)}</dt><dd>${fmt(i.urb_fim_ha, 1)} ha (${fmt(i.urb_fim_pct, 0)}% da área)</dd>
      <dt>População (2022)</dt><dd>${fmt(i.pop)}</dd></dl>`;
  } else if (tema === 'orla') {
    $('info-o').innerHTML = i.orla_km ? `<h3>${esc(nome)}</h3><p class="mun">${esc(munDe(nome))}</p><dl>
      <dt>Orla medida</dt><dd>${fmt(i.orla_km, 1)} km (fora do manguezal)</dd>
      <dt>Taxa mediana</dt><dd>${sinal(i.orla_taxa, 2)} m/ano</dd></dl>`
      : `<h3>${esc(nome)}</h3><p class="dica">Bairro sem orla aberta medida.</p>`;
  } else {
    $('info-c').innerHTML = `<h3>${esc(nome)}</h3><p class="mun">${esc(munDe(nome))}</p><dl>
      <dt>Superfície</dt><dd>${fmt(i.lst_c, 1)} °C (${sinal(i.lst_anomalia)} °C da média)</dd>
      <dt>Vegetação</dt><dd>NDVI ${fmt(i.ndvi, 2)}</dd>
      <dt>Ruas sem árvores</dt><dd>${fmt(i.pct_sem_arvore, 0)}% dos moradores</dd>
      <dt>Renda média</dt><dd>R$ ${fmt(i.renda_media)}</dd>
      <dt>População</dt><dd>${fmt(i.pop)}</dd></dl>`;
  }
}

function serieManguezal() {
  const s = D.tem.serie_manguezal;
  const max = Math.max(...s.map((x) => x.ha));
  $('m-serie').setAttribute('aria-label', s.map((x) => `${x.ano}: ${fmt(x.ha)} ha`).join('; '));
  $('m-serie').innerHTML = s.map((x) => `<div class="barra" title="${x.ano}: ${fmt(x.ha)} ha">
    <i style="height:${Math.max(2, (x.ha / max) * 92)}%"></i><b>${String(x.ano).slice(2)}</b></div>`).join('');
  $('m-perda').textContent = fmt(D.tem.perda_total_ha);
  $('m-perda-rotulo').textContent = `hectares de manguezal perdidos de ${D.tem.anos[0]} a ${D.tem.anos.at(-1)} (ganho no período: ${fmt(D.tem.ganho_total_ha)} ha)`;
  const pm = D.tem.por_municipio || {};
  $('m-municipios').innerHTML = `<thead><tr><th>Município</th><th>${D.tem.anos.at(-1)}</th><th>Perda</th><th>Ganho</th></tr></thead><tbody>`
    + Object.entries(pm).sort((a, b) => b[1].mangue_fim_ha - a[1].mangue_fim_ha)
      .map(([m, v]) => `<tr><td>${esc(m)}</td><td>${fmt(v.mangue_fim_ha)} ha</td><td>${fmt(v.perda_ha)} ha</td><td>${fmt(v.ganho_ha)} ha</td></tr>`).join('') + '</tbody>';
  $('m-lbl-inicio').textContent = `Manguezal em ${D.tem.anos[0]}`;
  $('m-lbl-fim').textContent = `Manguezal em ${D.tem.anos.at(-1)}`;
  const c = D.tem.calibracao;
  $('m-metodo').textContent = `Composições Landsat da estação seca (julho a dezembro), em janelas de três anos centradas em cada época. Um pixel de 30 m é manguezal quando tem vegetação densa (NDVI ≥ ${fmt(c.t_ndvi, 2)}), umidade sob a copa (MNDWI ≥ ${fmt(c.t_mndwi, 2)}) e fica a até ${fmt(c.t_dist)} m da água das marés. Os limiares foram calibrados contra o manguezal do ESA WorldCover 2021: precisão ${fmt(c.precisao * 100)}%, revocação ${fmt(c.revocacao * 100)}%, F1 ${fmt(c.f1, 2)}. Perda = manguezal em ao menos duas das três primeiras épocas e ausente nas duas últimas. Épocas antigas (Landsat 5) não têm referência para conferir, então a série é estimativa.`;
}

function painelCalor() {
  const lista = Object.entries(D.indB).filter(([, v]) => v.lst_anomalia !== null && v.pop >= 2000);
  const anoms = lista.map(([, v]) => v.lst_anomalia).sort((a, b) => a - b);
  const p = (q) => anoms[Math.floor(q * (anoms.length - 1))];
  $('c-amplitude').textContent = `${fmt(p(0.95) - p(0.05), 1)} °C`;
  const top = lista.sort((a, b) => b[1].lst_anomalia - a[1].lst_anomalia).slice(0, 10);
  $('c-ranking').innerHTML = top.map(([n, v]) => `<li data-bairro="${esc(n)}">${esc(n)} <small>${sinal(v.lst_anomalia)} °C · NDVI ${fmt(v.ndvi, 2)} · ${fmt(v.pop)} hab.</small></li>`).join('');
  $('c-ranking').querySelectorAll('li').forEach((li) => li.addEventListener('click', () => irPara(li.dataset.bairro)));

  // correlações por setor (Pearson), só setores com dados
  const S = Object.values(D.indS).filter((v) => v.lst_c !== null && v.pop > 50);
  const corr = (k1, k2) => {
    const xs = S.filter((v) => v[k1] !== null && v[k2] !== null);
    const n = xs.length; if (n < 30) return null;
    const mx = xs.reduce((s, v) => s + v[k1], 0) / n, my = xs.reduce((s, v) => s + v[k2], 0) / n;
    let a = 0, b = 0, c = 0;
    xs.forEach((v) => { a += (v[k1] - mx) * (v[k2] - my); b += (v[k1] - mx) ** 2; c += (v[k2] - my) ** 2; });
    return a / Math.sqrt(b * c);
  };
  const rV = corr('lst_c', 'ndvi'), rR = corr('lst_c', 'renda_media'), rA = corr('lst_c', 'pct_sem_arvore');
  const forca = (r) => (Math.abs(r) >= 0.6 ? 'forte' : Math.abs(r) >= 0.3 ? 'moderada' : 'fraca');
  $('c-achado').textContent = `Nos ${fmt(S.length)} setores urbanos, quanto mais vegetação, menor a temperatura de superfície (correlação ${forca(rV)}, r = ${fmt(rV, 2)}). `
    + `Com a renda, a relação é ${forca(rR)} (r = ${fmt(rR, 2)}); com o percentual de moradores em ruas sem árvores (Censo), r = ${fmt(rA, 2)}. Correlação não é causa.`;
  $('c-metodo').textContent = `Temperatura de superfície do Landsat 8/9 (Coleção 2, banda térmica), mediana das passagens sem nuvem de julho a dezembro de ${D.tem.anos.at(-1) - 2} a ${D.tem.anos.at(-1)}, por volta das 10h. É a temperatura do chão e dos telhados, não do ar. A mediana da ilha é ${fmt(D.tem.lst_mediana_cidade, 1)} °C; a anomalia do bairro é a média dos seus setores, ponderada pela população, menos essa mediana. Vegetação pelo NDVI da mesma composição. Renda e arborização: Censo 2022.`;
}

function painelUrbano() {
  const U = D.tem.urbano;
  if (!U) return;
  const s = U.serie, max = Math.max(...s.map((x) => x.ha));
  $('u-serie').setAttribute('aria-label', s.map((x) => `${x.ano}: ${fmt(x.ha)} ha`).join('; '));
  $('u-serie').innerHTML = s.map((x) => `<div class="barra" title="${x.ano}: ${fmt(x.ha)} ha">
    <i style="height:${Math.max(2, (x.ha / max) * 92)}%;background:#bd0026"></i><b>${String(x.ano).slice(2)}</b></div>`).join('');
  const ini = s[0].ha, fim = s.at(-1).ha;
  $('u-fator').textContent = `${fmt(fim / ini, 1)}×`;
  $('u-rotulo').textContent = `a área construída da ilha de ${U.anos[0]} a ${U.anos.at(-1)}: de ${fmt(ini)} para ${fmt(fim)} ha`;
  $('u-municipios').innerHTML = `<thead><tr><th>Município</th><th>${U.anos[0]}</th><th>${U.anos.at(-1)}</th><th>Cresc.</th></tr></thead><tbody>`
    + Object.entries(U.por_municipio).sort((a, b) => b[1].ha_fim - a[1].ha_fim)
      .map(([m, v]) => `<tr><td>${esc(m)}</td><td>${fmt(v.ha_inicio)} ha</td><td>${fmt(v.ha_fim)} ha</td><td>${fmt(v.ha_fim / Math.max(v.ha_inicio, 1), 1)}×</td></tr>`).join('') + '</tbody>';
  const top = Object.entries(D.indB).filter(([, v]) => v.urb_fim_ha !== undefined)
    .map(([n, v]) => [n, v, v.urb_fim_ha - v.urb_ini_ha]).sort((a, b) => b[2] - a[2]).slice(0, 10);
  $('u-ranking').innerHTML = top.map(([n, v, d]) => `<li data-bairro="${esc(n)}">${esc(n)} <small>+${fmt(d)} ha · ${fmt(v.urb_ini_pct, 0)}% → ${fmt(v.urb_fim_pct, 0)}% construído</small></li>`).join('');
  $('u-ranking').querySelectorAll('li').forEach((li) => li.addEventListener('click', () => irPara(li.dataset.bairro)));
  const so = U.sobre, tot = so.manguezal + so.vegetacao + so.outros;
  $('u-achado').textContent = `Dos ${fmt(tot)} ha que viraram cidade depois de ${U.anos[0]}, ${fmt(100 * so.vegetacao / tot)}% eram vegetação (mata, capoeira, campo), ${fmt(100 * so.manguezal / tot, 1)}% eram manguezal e o resto era solo exposto ou outra cobertura.`
    + ' Crescimento por município: ' + Object.entries(U.por_municipio).map(([m, v]) => [m, v.ha_fim / Math.max(v.ha_inicio, 1)]).sort((a, b) => b[1] - a[1]).map(([m, f]) => `${m} ${fmt(f, 1)}×`).join(', ') + '.';
  const c = U.calibracao;
  $('u-metodo').textContent = `Mesmas composições Landsat da estação seca usadas nos manguezais. Um pixel de 30 m é construído quando a vegetação na vizinhança 3×3 é rala (NDVI ≤ ${fmt(c.t_ndvi, 3)}) e não há água (MNDWI ≤ ${fmt(c.t_mndwi, 2)}). Limiares calibrados contra a classe "construído" do ESA WorldCover 2021: precisão ${fmt(c.precisao * 100)}%, revocação ${fmt(c.revocacao * 100)}%, F1 ${fmt(c.f1, 2)}. Como cidade raramente volta a ser mato, a época de urbanização é a primeira a partir da qual o pixel segue construído em ao menos ${fmt(U.persistencia * 100)}% das épocas seguintes. Solo exposto de obra, areia e pedreira podem ser contados como construídos.`;
}

function desenharOrla() {
  const ver = tema === 'orla' && D.orlaT;
  if (orlaTr) { mapa.removeLayer(orlaTr); orlaTr = null; }
  if (orlaLn) { mapa.removeLayer(orlaLn); orlaLn = null; }
  if (!ver) return;
  if ($('o-linhas').checked) {
    const anos = D.orlaL.features.map((f) => f.properties.ano);
    orlaLn = L.geoJSON(D.orlaL, { interactive: false,
      style: (f) => ({ color: f.properties.ano === Math.min(...anos) ? '#6a3d9a' : '#111', weight: 1.5, opacity: 0.8, dashArray: f.properties.ano === Math.min(...anos) ? '4 3' : null }) }).addTo(mapa);
  }
  const comMangue = $('o-mangue').checked;
  orlaTr = L.geoJSON(D.orlaT, {
    filter: (f) => comMangue || !f.properties.mangue,
    style: (f) => ({ color: COR_ORLA[f.properties.classe], weight: f.properties.mangue ? 2 : 4, opacity: f.properties.mangue ? 0.55 : 0.95 }),
    onEachFeature: (f, l) => l.on('click', () => {
      const p = f.properties;
      $('info-o').innerHTML = `<h3>${esc(p.bairro)}</h3><p class="mun">${esc(p.municipio)}${p.mangue ? ' · margem de manguezal' : ''}</p><dl>
        <dt>Taxa</dt><dd>${sinal(p.taxa, 2)} m/ano</dd><dt>Deslocamento total</dt><dd>${sinal(p.nsm, 0)} m</dd><dt>Épocas medidas</dt><dd>${p.n}</dd></dl>`;
    }),
  }).addTo(mapa);
}

function painelOrla() {
  const O = D.tem.orla;
  if (!O) return;
  const ab = O.aberta, e0 = O.epocas[0].pasta, e1 = O.epocas.at(-1).pasta;
  $('o-km').textContent = `${fmt(ab.km_erosao)} km`;
  $('o-rotulo').textContent = `de orla aberta (fora do manguezal) em recuo de ${e0} a ${e1}, de ${fmt(ab.km)} km medidos; ${fmt(ab.km_erosao_forte)} km recuaram 2 m por ano ou mais, e ${fmt(ab.km_acrescimo)} km avançaram`;
  $('o-municipios').innerHTML = `<thead><tr><th>Município</th><th>Orla</th><th>Recuo</th><th>Avanço</th></tr></thead><tbody>`
    + Object.entries(O.por_municipio).sort((a, b) => b[1].km - a[1].km)
      .map(([m, v]) => `<tr><td>${esc(m)}</td><td>${fmt(v.km)} km</td><td>${fmt(v.km_erosao)} km</td><td>${fmt(v.km_acrescimo)} km</td></tr>`).join('') + '</tbody>';
  $('o-ranking').innerHTML = O.bairros_erosao.map((r) => `<li data-bairro="${esc(r.bairro)}">${esc(r.bairro)} <small>${fmt(r.km, 1)} km em recuo · mediana ${sinal(r.taxa, 1)} m/ano</small></li>`).join('');
  $('o-ranking').querySelectorAll('li').forEach((li) => li.addEventListener('click', () => irPara(li.dataset.bairro)));
  $('o-metodo').textContent = `A maré na ilha passa de 6 m, então uma imagem isolada mostra a água numa hora qualquer. Para cada época foram somadas todas as passagens Landsat sem nuvem (${O.epocas.map((e) => `${e.pasta}: ${e.cenas}`).join(', ')} cenas, cada época numa janela de 3 a 5 anos), em dias e fases de maré variados. A fração de vezes em que cada pixel estava com água (MNDWI > 0) mede quanto tempo ele fica submerso; a curva de 50% é a linha de maré média, comparável entre épocas. Transectos a cada ${fmt(O.passo_m)} m, perpendiculares à costa de ${e1}; a taxa é a inclinação da reta posição × ano. Abaixo de ${fmt(O.estavel, 1)} m/ano em módulo conta como estável, porque o pixel tem 30 m. Margens com manguezal logo atrás ficam separadas: lá a linha muda por outros motivos.`;
}

function desenharZonas() {
  if (zonasLyr) { mapa.removeLayer(zonasLyr); zonasLyr = null; }
  const T = D.tem.turbidez;
  if (tema !== 'baias' || !T) return;
  const sel = $('t-zona').value;
  zonasLyr = L.layerGroup(Object.entries(T.zonas).map(([k, z]) => {
    const [x0, y0, x1, y1] = z.caixa;
    return L.rectangle([[y0, x0], [y1, x1]], { color: '#111', weight: k === sel ? 2.5 : 1, dashArray: k === sel ? null : '4 3', fill: false })
      .bindTooltip(z.nome).on('click', () => { $('t-zona').value = k; serieTurbidez(); desenharZonas(); });
  })).addTo(mapa);
}

function serieTurbidez() {
  const T = D.tem.turbidez, k = $('t-zona').value, s = T.mensal[k];
  const max = Math.max(...s.map((x) => x.fnu || 0));
  $('t-serie').setAttribute('aria-label', s.map((x) => `${MESES[x.mes - 1]}: ${x.fnu ?? 'sem imagem'} FNU`).join('; '));
  $('t-serie').innerHTML = s.map((x) => `<div class="barra" title="${MESES[x.mes - 1]}: ${x.fnu === null ? 'sem imagem limpa' : fmt(x.fnu) + ' FNU'} (${x.n} imagens)">
    <i style="height:${x.fnu === null ? 0 : Math.max(2, (x.fnu / max) * 92)}%;background:${x.mes <= 6 ? '#2171b5' : '#d94801'}"></i><b class="${x.fnu === null ? 'vazio' : ''}">${MESES[x.mes - 1][0]}</b></div>`).join('');
  $('t-cap').textContent = `${T.zonas[k].nome}: mediana das imagens de cada mês, ${T.periodo[0].slice(0, 4)}–${T.periodo[1].slice(0, 4)} (FNU; azul = chuvosa, laranja = seca)`;
}

function painelTurbidez() {
  const T = D.tem.turbidez;
  if (!T) return;
  const ch = T.estacoes.chuvosa, se = T.estacoes.seca;
  $('t-razao').textContent = `${fmt(se.mediana_fnu)} FNU`;
  $('t-rotulo').textContent = `turbidez típica da água nas baías na estação seca (${fmt(ch.mediana_fnu)} FNU na chuvosa); água transparente fica abaixo de 5 FNU (FNU é a unidade de turbidez; quanto maior, mais barrenta)`;
  $('t-zona').innerHTML = Object.entries(T.zonas).map(([k, z]) => `<option value="${k}">${esc(z.nome)}</option>`).join('');
  $('t-zona').addEventListener('change', () => { serieTurbidez(); desenharZonas(); });
  serieTurbidez();
  $('t-achado').textContent = `Na estação seca, ${fmt(se.area_km2_acima_100)} km² das baías ficam tipicamente acima de 100 FNU; na chuvosa, ${fmt(ch.area_km2_acima_100)} km². Ao contrário do que se espera de plumas de rio, a água fica mais turva no segundo semestre, quando os ventos alísios são mais fortes e as ondas e correntes de maré revolvem o fundo de lama das baías rasas; em junho e julho, com vento fraco, ela clareia. A água mais turva acompanha o canal do Itaqui e as margens rasas.`;
  $('t-metodo').textContent = `Sentinel-2 (nível 2A, correção atmosférica Sen2Cor), ${T.datas} datas sem nuvem sobre a água de ${T.periodo[0].split('-').reverse().join('/')} a ${T.periodo[1].split('-').reverse().join('/')}, em grade de 60 m. Água = classe "água" da máscara de cena. Turbidez estimada pelo algoritmo de Dogliotti e colaboradores (2015): banda vermelha para água pouco turva e infravermelho próximo para água muito turva. A camada de cada estação é a média geométrica das datas; só entram pixels vistos como água em pelo menos ${T.min_obs} datas, o que tira terra e lama exposta na maré baixa. Os valores são estimativa de satélite, úteis para comparar lugares e meses, não substituem medição em campo. A maré e o vento mudam a turbidez de um dia para o outro.`;
}

function selecionar(l) {
  if (selecionada) selecionada.setStyle(estiloBairro(selecionada.feature));
  selecionada = l;
  l.setStyle(ESTILO_SEL);
  l.bringToFront();
}

function irPara(nome) {
  const l = porNome.get(nome.toLocaleLowerCase('pt-BR'));
  if (!l) return;
  mapa.fitBounds(l.getBounds(), { maxZoom: 15 });
  l.fire('click');
}

async function json(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.json();
}

async function iniciar() {
  const [bairros, tem, indB, indS, orlaT, orlaL] = await Promise.all([
    json('dados/bairros.geojson'), json('dados/tematico.json'),
    json('dados/indicadores_bairros.json'), json('dados/indicadores_setores.json'),
    json('dados/orla_transectos.geojson').catch(() => null), json('dados/orla_linhas.geojson').catch(() => null),
  ]);
  D = { tem, indB, indS, orlaT, orlaL };

  camadaBairros = L.geoJSON(bairros, {
    style: estiloBairro,
    onEachFeature: (f, l) => {
      porNome.set(f.properties.bairro.toLocaleLowerCase('pt-BR'), l);
      l.bindTooltip(() => {
        const i = indB[f.properties.bairro] || {};
        return tema === 'calor' ? `${esc(f.properties.bairro)}: ${sinal(i.lst_anomalia)} °C` : esc(f.properties.bairro);
      }, { sticky: true });
      l.on('click', () => { selecionar(l); infoBairro(f.properties.bairro); });
    },
  }).addTo(mapa);
  mapa.fitBounds(camadaBairros.getBounds(), { padding: [10, 10] });

  const lista = $('lista-bairros');
  bairros.features.map((f) => f.properties.bairro).sort((a, b) => a.localeCompare(b, 'pt-BR'))
    .forEach((n) => lista.append(new Option(n)));

  serieManguezal();
  painelCalor();
  painelUrbano();
  painelOrla();
  painelTurbidez();
  atualizarCamada();
}

document.querySelectorAll('.abas button').forEach((b) => b.addEventListener('click', () => trocarTema(b.dataset.tema)));
document.querySelectorAll('input[name="m-camada"], input[name="c-camada"], input[name="t-camada"], #o-mangue, #o-linhas').forEach((r) => r.addEventListener('change', atualizarCamada));
$('busca').addEventListener('change', (e) => irPara(e.target.value.trim()));

iniciar().catch((err) => {
  $('info-m').innerHTML = `<p class="dica">Não foi possível carregar os dados (${esc(err.message)}).</p>`;
});

// Diálogo "Sobre": abre sozinho na primeira visita
(() => {
  const dlg = $('sobre');
  $('abrir-sobre').addEventListener('click', () => dlg.showModal());
  dlg.addEventListener('click', (e) => { if (e.target === dlg) dlg.close(); });
  dlg.addEventListener('close', () => { try { localStorage.setItem('obs-sobre-visto', '1'); } catch (_) {} });
  let visto = null;
  try { visto = localStorage.getItem('obs-sobre-visto'); } catch (_) {}
  if (!visto) dlg.showModal();
})();
