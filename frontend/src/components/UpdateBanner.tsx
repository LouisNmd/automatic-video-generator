import { useEffect, useState } from "react";
import { api, type UpdateInfo } from "../api/client";

/** "A new version is available" banner (GitHub Releases); the app never updates itself. */
export function UpdateBanner() {
  const [info, setInfo] = useState<UpdateInfo | null>(null);
  useEffect(() => {
    api<UpdateInfo>("/api/update").then(setInfo, () => setInfo(null));
  }, []);
  if (!info?.available || !info.url) return null;
  return (
    <div className="banner" role="status">
      Nouvelle version disponible : <strong>{info.latest}</strong> (vous avez {info.current}).{" "}
      <a href={info.url} target="_blank" rel="noreferrer">
        Télécharger
      </a>{" "}
      — ouvrez le zip, glissez l'app dans Applications, puis Réglages Système › Confidentialité et sécurité › « Ouvrir
      quand même ».
    </div>
  );
}
