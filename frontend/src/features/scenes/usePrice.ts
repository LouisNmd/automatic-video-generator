import { useEffect, useState } from "react";
import { readPlan } from "../../api/runs";

/** The price of an action read from the plan route (free); null while unknown or when nothing is paid. */
export function usePrice(path: string, version: string | undefined): number | null {
  const [price, setPrice] = useState<{ path: string; usd: number } | null>(null);
  useEffect(() => {
    readPlan(path).then(
      (plan) => setPrice({ path, usd: plan.usd_high }),
      () => setPrice(null),
    );
  }, [path, version]);
  return price && price.path === path && price.usd > 0 ? price.usd : null;
}
