import type { ResultsList } from "../api/client";
import { Panel } from "../ui/Panel";
import { Table } from "../ui/Table";

/**
 * Videos grouped by variant (#105). Numbers, not a verdict: with 2-3 videos a week a difference is not a proof, so a
 * group only shows averages from `min_videos` videos with a reading, and the number of videos is always shown.
 */
export function VariantComparison({ list }: { list: ResultsList }) {
  const comparisons = list.comparisons ?? [];
  const compared = list.compared ?? [];
  const min = list.min_videos ?? 5;
  if (comparisons.length === 0) return null;
  return (
    <Panel title="Comparer les variantes" level={3} className="variants" aria-label="Comparaison des variantes">
      <p className="warning small" role="note">
        Avec 2 ou 3 vidéos par semaine, une différence n'est pas une preuve : les moyennes ne s'affichent qu'à partir de{" "}
        {min} vidéos relevées dans un groupe, et rien n'est conclu ici. Un chiffre plus haut peut n'être que de la chance.
      </p>
      <p className="muted small">
        Les durées moyennes de visionnage ne mesurent pas l'accroche : YouTube les calcule sur les vues engagées, sans
        ceux qui balaient tout de suite. Pour l'accroche, regardez « Part restée après les premières secondes ».
      </p>
      {(list.unrecorded ?? 0) > 0 ? (
        <p className="muted small">
          {list.unrecorded} vidéo(s) publiée(s) n'ont pas de variantes enregistrées (montées avant le journal) : elles ne
          comptent dans aucun groupe.
        </p>
      ) : null}
      {comparisons.map((comparison) => (
        <div key={comparison.key} className="variant">
          <h4>{comparison.label}</h4>
          <Table className="metrics">
            <tbody>
              {(comparison.groups ?? []).map((group) => {
                const measured = group.measured ?? {};
                return (
                  <tr key={group.value}>
                    <th scope="row">
                      {group.label} <span className="muted small">({group.videos} vidéo{group.videos > 1 ? "s" : ""})</span>
                    </th>
                    <td>
                      {Object.keys(group.means ?? {}).length === 0 ? (
                        <span className="muted small">
                          Trop peu de vidéos relevées pour comparer ({Object.values(measured).reduce((a, b) => a + b, 0)} sur {min}{" "}
                          nécessaires).
                        </span>
                      ) : (
                        Object.entries(group.means ?? {}).map(([platform, values]) => (
                          <div key={platform} className="small">
                            <strong>{platform === "youtube" ? "YouTube" : "Instagram"}</strong> ({measured[platform]} vidéos) :{" "}
                            {compared
                              .filter((m) => m.platform === platform && values[m.name] !== undefined)
                              .map((m) => `${m.label} ${values[m.name]}`)
                              .join(" · ")}
                          </div>
                        ))
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        </div>
      ))}
    </Panel>
  );
}
