import { useMemo, useState } from 'react';
import { fmtEntier, fmtMontant, fmtPct } from '../format.js';

/*
 * Graphiques des secteurs en alerte (onglet Alertes secteurs).
 * Lit les mêmes lignes que le tableau : on ne garde que les chutes et les baisses.
 *   - bandeau de chiffres clés ;
 *   - perte par zone (chute / baisse empilées) ;
 *   - 10 centres qui perdent le plus ;
 *   - 10 secteurs qui perdent le plus ;
 *   - nombre de secteurs par tranche de variation.
 * Aucun appel serveur : tout est calculé à partir de `lignes`.
 */

const ROUGE = '#B42318';
const AMBRE = '#E8A23A';
const NAVY = '#0C2D5C';

const estChute = (l) => l.statut_code === 'SECT_CHUTE';
const estBaisse = (l) => l.statut_code === 'SECT_BAISSE';
const perte = (l) => Math.max(0, -(Number(l.ecart) || 0));
const court = (v) => {
  const a = Math.abs(v);
  if (a >= 1e6) return `${(v / 1e6).toLocaleString('fr-FR', { maximumFractionDigits: 1 })} M`;
  if (a >= 1e3) return `${Math.round(v / 1e3).toLocaleString('fr-FR')} k`;
  return Math.round(v).toLocaleString('fr-FR');
};

function grouper(lignes, cle, libelle) {
  const m = new Map();
  for (const l of lignes) {
    const k = cle(l) ?? '—';
    const g = m.get(k) || { cle: k, libelle: libelle(l), chute: 0, baisse: 0, nbChute: 0, nbBaisse: 0 };
    if (estChute(l)) { g.chute += perte(l); g.nbChute += 1; } else { g.baisse += perte(l); g.nbBaisse += 1; }
    m.set(k, g);
  }
  return [...m.values()].map((g) => ({ ...g, total: g.chute + g.baisse, nb: g.nbChute + g.nbBaisse }))
    .sort((a, b) => b.total - a.total);
}

/* Barres horizontales empilées chute / baisse, valeur en bout de barre. */
function Barres({ titre, sousTitre, donnees, max = 10 }) {
  const lignes = donnees.slice(0, max);
  const haut = lignes.length ? lignes[0].total || 1 : 1;
  return (
    <figure className="ga-carte">
      <figcaption className="ga-titre">{titre}{sousTitre && <span className="ga-sous">{sousTitre}</span>}</figcaption>
      {!lignes.length ? <p className="ga-vide">Aucun secteur en alerte.</p> : (
        <ul className="ga-barres">
          {lignes.map((g) => (
            <li key={g.cle} className="ga-ligne" title={`${g.libelle} — perte ${fmtMontant(g.total)} MRU · ${g.nbChute} en chute, ${g.nbBaisse} en baisse`}>
              <span className="ga-lib">{g.libelle}</span>
              <span className="ga-piste">
                <span className="ga-seg" style={{ width: `${(100 * g.chute) / haut}%`, background: ROUGE }} />
                <span className="ga-seg" style={{ width: `${(100 * g.baisse) / haut}%`, background: AMBRE }} />
                <span className="ga-val">{court(g.total)} <small>· {g.nb} sect.</small></span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </figure>
  );
}

/* Top secteurs : barre de perte + % de variation. */
function TopSecteurs({ lignes }) {
  const top = [...lignes].sort((a, b) => perte(b) - perte(a)).slice(0, 10);
  const haut = top.length ? perte(top[0]) || 1 : 1;
  return (
    <figure className="ga-carte">
      <figcaption className="ga-titre">10 secteurs qui perdent le plus<span className="ga-sous">montant perdu et variation</span></figcaption>
      {!top.length ? <p className="ga-vide">Aucun secteur en alerte.</p> : (
        <ul className="ga-barres">
          {top.map((l) => (
            <li key={l.sect_id || `${l.centre}-${l.secteur}`} className="ga-ligne"
                title={`${l.nom_centre} — secteur ${l.secteur} : ${fmtMontant(l.cumul)} contre ${fmtMontant(l.cumul_ref)} (${fmtPct(l.variation_pct)})`}>
              <span className="ga-lib">{l.nom_centre} <b>· {l.secteur}</b></span>
              <span className="ga-piste">
                <span className="ga-seg" style={{ width: `${(100 * perte(l)) / haut}%`, background: estChute(l) ? ROUGE : AMBRE }} />
                <span className="ga-val">{court(perte(l))} <small className="ga-pct">{fmtPct(l.variation_pct)}</small></span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </figure>
  );
}

/* Colonnes : nombre de secteurs par tranche de variation. */
function Tranches({ lignes }) {
  const tranches = [
    { lib: '−15 à −25 %', min: -25, max: -15 },
    { lib: '−25 à −40 %', min: -40, max: -25 },
    { lib: '−40 à −60 %', min: -60, max: -40 },
    { lib: '−60 à −80 %', min: -80, max: -60 },
    { lib: 'moins de −80 %', min: -1000, max: -80 },
  ].map((t) => ({ ...t, n: lignes.filter((l) => Number(l.variation_pct) <= t.max && Number(l.variation_pct) > t.min).length }));
  const haut = Math.max(1, ...tranches.map((t) => t.n));
  return (
    <figure className="ga-carte">
      <figcaption className="ga-titre">Gravité des chutes<span className="ga-sous">nombre de secteurs par tranche de variation</span></figcaption>
      <div className="ga-colonnes">
        {tranches.map((t, i) => (
          <div key={t.lib} className="ga-col" title={`${t.n} secteur(s) entre ${t.lib}`}>
            <span className="ga-col-n">{t.n}</span>
            <span className="ga-col-barre" style={{ height: `${(100 * t.n) / haut}%`, opacity: 0.45 + i * 0.13, background: ROUGE }} />
            <span className="ga-col-lib">{t.lib}</span>
          </div>
        ))}
      </div>
    </figure>
  );
}

export default function GraphesAlertes({ lignes }) {
  const [ouvert, setOuvert] = useState(() => {
    try { return localStorage.getItem('alertes_graphes') !== '0'; } catch { return true; }
  });
  const alertes = useMemo(() => (lignes || []).filter((l) => estChute(l) || estBaisse(l)), [lignes]);
  const parZone = useMemo(() => grouper(alertes, (l) => l.zone, (l) => l.zone || '—'), [alertes]);
  const parCentre = useMemo(() => grouper(alertes, (l) => l.centre, (l) => `${l.nom_centre || l.centre}`), [alertes]);
  const nbChute = alertes.filter(estChute).length;
  const nbBaisse = alertes.length - nbChute;
  const perteTot = alertes.reduce((s, l) => s + perte(l), 0);
  const perteChute = alertes.filter(estChute).reduce((s, l) => s + perte(l), 0);

  const basculer = () => {
    const v = !ouvert;
    setOuvert(v);
    try { localStorage.setItem('alertes_graphes', v ? '1' : '0'); } catch { /* sans stockage */ }
  };

  return (
    <section className="ga">
      <div className="ga-entete">
        <h3>Vue d’ensemble des secteurs en alerte</h3>
        <span className="ga-legende"><i style={{ background: ROUGE }} /> chute <i style={{ background: AMBRE }} /> baisse</span>
        <button type="button" className="btn btn-petit" onClick={basculer}>{ouvert ? 'Masquer les graphiques' : 'Afficher les graphiques'}</button>
      </div>
      {ouvert && (
        <>
          <div className="ga-kpis">
            <div className="ga-kpi"><span>Secteurs en chute</span><b style={{ color: ROUGE }}>{fmtEntier(nbChute)}</b></div>
            <div className="ga-kpi"><span>Secteurs en baisse</span><b style={{ color: '#B45309' }}>{fmtEntier(nbBaisse)}</b></div>
            <div className="ga-kpi"><span>Perte totale (MRU)</span><b style={{ color: NAVY }}>{fmtMontant(Math.round(perteTot))}</b><small>dont {court(perteChute)} en chute</small></div>
            <div className="ga-kpi"><span>Centres touchés</span><b style={{ color: NAVY }}>{fmtEntier(parCentre.length)}</b><small>{parZone.length} zone(s)</small></div>
          </div>
          <div className="ga-grille">
            <Barres titre="Perte par zone" sousTitre="montant perdu, chute et baisse" donnees={parZone} max={12} />
            <Barres titre="10 centres qui perdent le plus" sousTitre="montant perdu et nombre de secteurs" donnees={parCentre} />
            <TopSecteurs lignes={alertes} />
            <Tranches lignes={alertes} />
          </div>
        </>
      )}
    </section>
  );
}
