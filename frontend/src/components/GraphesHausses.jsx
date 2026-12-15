import { useMemo } from 'react';
import { fmtEntier, fmtMontant, fmtPct } from '../format.js';

/*
 * Secteurs en HAUSSE (onglet Alertes secteurs, vue « Secteurs en hausse »).
 * Pour information seulement : aucune alerte, aucune pastille.
 * Mêmes lignes que les alertes ; on garde les secteurs comparables (référence
 * suffisante) dont la variation dépasse le seuil choisi.
 */

const VERT = '#15803D';
const VERT_CLAIR = '#4ADE80';
const NAVY = '#0C2D5C';

export const SEUILS_HAUSSE = [20, 40, 80];

export function filtrerHausses(lignes, seuil) {
  return (lignes || []).filter((l) => l.statut_code !== 'SECT_SANS_REF'
    && l.variation_pct != null && Number(l.variation_pct) >= seuil && Number(l.ecart) > 0);
}

const gain = (l) => Math.max(0, Number(l.ecart) || 0);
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
    const g = m.get(k) || { cle: k, libelle: libelle(l), total: 0, nb: 0 };
    g.total += gain(l);
    g.nb += 1;
    m.set(k, g);
  }
  return [...m.values()].sort((a, b) => b.total - a.total);
}

function Barres({ titre, sousTitre, donnees, max = 10 }) {
  const lignes = donnees.slice(0, max);
  const haut = lignes.length ? lignes[0].total || 1 : 1;
  return (
    <figure className="ga-carte">
      <figcaption className="ga-titre">{titre}<span className="ga-sous">{sousTitre}</span></figcaption>
      {!lignes.length ? <p className="ga-vide">Aucun secteur en hausse au-dessus du seuil.</p> : (
        <ul className="ga-barres">
          {lignes.map((g) => (
            <li key={g.cle} className="ga-ligne" title={`${g.libelle} — gain ${fmtMontant(g.total)} MRU · ${g.nb} secteur(s)`}>
              <span className="ga-lib">{g.libelle}</span>
              <span className="ga-piste">
                <span className="ga-seg" style={{ width: `${(100 * g.total) / haut}%`, background: `linear-gradient(90deg, ${VERT}, ${VERT_CLAIR})` }} />
                <span className="ga-val">+{court(g.total)} <small>· {g.nb} sect.</small></span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </figure>
  );
}

function TopSecteurs({ lignes }) {
  const top = [...lignes].sort((a, b) => gain(b) - gain(a)).slice(0, 10);
  const haut = top.length ? gain(top[0]) || 1 : 1;
  return (
    <figure className="ga-carte">
      <figcaption className="ga-titre">10 secteurs qui progressent le plus<span className="ga-sous">montant gagné et variation</span></figcaption>
      {!top.length ? <p className="ga-vide">Aucun secteur en hausse au-dessus du seuil.</p> : (
        <ul className="ga-barres">
          {top.map((l) => (
            <li key={l.sect_id || `${l.centre}-${l.secteur}`} className="ga-ligne"
                title={`${l.nom_centre} — secteur ${l.secteur} : ${fmtMontant(l.cumul)} contre ${fmtMontant(l.cumul_ref)} (+${fmtPct(l.variation_pct)})`}>
              <span className="ga-lib">{l.nom_centre} <b>· {l.secteur}</b></span>
              <span className="ga-piste">
                <span className="ga-seg" style={{ width: `${(100 * gain(l)) / haut}%`, background: `linear-gradient(90deg, ${VERT}, ${VERT_CLAIR})` }} />
                <span className="ga-val">+{court(gain(l))} <small style={{ color: VERT, fontWeight: 700 }}>+{fmtPct(l.variation_pct)}</small></span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </figure>
  );
}

function Tranches({ lignes }) {
  const tranches = [
    { lib: '+20 à +40 %', min: 20, max: 40 },
    { lib: '+40 à +80 %', min: 40, max: 80 },
    { lib: '+80 à +150 %', min: 80, max: 150 },
    { lib: '+150 à +300 %', min: 150, max: 300 },
    { lib: 'plus de +300 %', min: 300, max: 1e9 },
  ].map((t) => ({ ...t, n: lignes.filter((l) => Number(l.variation_pct) >= t.min && Number(l.variation_pct) < t.max).length }));
  const haut = Math.max(1, ...tranches.map((t) => t.n));
  return (
    <figure className="ga-carte">
      <figcaption className="ga-titre">Ampleur des hausses<span className="ga-sous">nombre de secteurs par tranche de variation</span></figcaption>
      <div className="ga-colonnes">
        {tranches.map((t, i) => (
          <div key={t.lib} className="ga-col" title={`${t.n} secteur(s) : ${t.lib}`}>
            <span className="ga-col-n">{t.n}</span>
            <span className="ga-col-barre" style={{ height: `${(100 * t.n) / haut}%`, opacity: 0.45 + i * 0.13, background: VERT }} />
            <span className="ga-col-lib">{t.lib}</span>
          </div>
        ))}
      </div>
    </figure>
  );
}

export default function GraphesHausses({ hausses, seuil, setSeuil }) {
  const parZone = useMemo(() => grouper(hausses, (l) => l.zone, (l) => l.zone || '—'), [hausses]);
  const parCentre = useMemo(() => grouper(hausses, (l) => l.centre, (l) => `${l.nom_centre || l.centre}`), [hausses]);
  const gainTot = hausses.reduce((s, l) => s + gain(l), 0);
  return (
    <section className="ga">
      <div className="ga-entete">
        <h3>Secteurs en hausse <span style={{ fontWeight: 400, fontSize: 12, color: '#64748B' }}>— pour information, sans alerte</span></h3>
        <div className="segment" role="group" aria-label="Seuil de hausse" style={{ marginLeft: 'auto' }}>
          {SEUILS_HAUSSE.map((s) => (
            <button key={s} type="button" className={`segment-btn${seuil === s ? ' actif' : ''}`} aria-pressed={seuil === s} onClick={() => setSeuil(s)}>
              ≥ +{s} %
            </button>
          ))}
        </div>
      </div>
      <div className="ga-kpis">
        <div className="ga-kpi"><span>Secteurs en hausse</span><b style={{ color: VERT }}>{fmtEntier(hausses.length)}</b><small>variation ≥ +{seuil} %</small></div>
        <div className="ga-kpi"><span>Gain total (MRU)</span><b style={{ color: VERT }}>+{fmtMontant(Math.round(gainTot))}</b></div>
        <div className="ga-kpi"><span>Centres concernés</span><b style={{ color: NAVY }}>{fmtEntier(parCentre.length)}</b><small>{parZone.length} zone(s)</small></div>
        <div className="ga-kpi"><span>Meilleur centre</span><b style={{ color: NAVY, fontSize: 16 }}>{parCentre[0]?.libelle || '—'}</b><small>{parCentre[0] ? `+${court(parCentre[0].total)} MRU` : ''}</small></div>
      </div>
      <div className="ga-grille">
        <Barres titre="Gain par zone" sousTitre="montant gagné et nombre de secteurs" donnees={parZone} max={12} />
        <Barres titre="10 centres qui progressent le plus" sousTitre="montant gagné et nombre de secteurs" donnees={parCentre} />
        <TopSecteurs lignes={hausses} />
        <Tranches lignes={hausses} />
      </div>
    </section>
  );
}
