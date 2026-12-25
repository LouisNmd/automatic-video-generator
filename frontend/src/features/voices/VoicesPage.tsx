import { useEffect, useState } from "react";
import { type VoiceInfo } from "../../api/client";
import { useConfirm, withConfirmation } from "../../shared/Confirm";
import { MusicSection } from "./MusicSection";
import { finished } from "../../waitJob";
import { Field } from "../../ui/Field";
import { Button } from "../../ui/Button";
import { NumberInput, Select, TextInput } from "../../ui/inputs";
import { Notice } from "../../ui/Notice";
import { EmptyState } from "../../ui/EmptyState";
import { addVoice, searchVoices, testVoice, voiceSampleUrl } from "../../api/voices";
import { saveDefaultVoice, settingsForm } from "../../api/settings";

const DEFAULT_VOICE = "pNInz6obpgDQGcFmaJgB";

/** The app's `video-gen voices`: find a native French voice, add it, test it, use it. */
export function VoicesPage() {
  const [gender, setGender] = useState<"male" | "female">("male");
  const [search, setSearch] = useState("");
  const [count, setCount] = useState(15);
  const [voices, setVoices] = useState<VoiceInfo[] | null>(null);
  const [added, setAdded] = useState<Record<string, string>>({});
  const [samples, setSamples] = useState<Record<string, string>>({});
  const [testing, setTesting] = useState<string | null>(null);
  const [current, setCurrent] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState("");
  const ask = useConfirm();

  useEffect(() => {
    settingsForm().then(
      (f) => setCurrent(String((f.values as Record<string, unknown>).elevenlabs_voice_id ?? "")),
      () => undefined,
    );
  }, []);

  const find = async () => {
    setError(null);
    try {
      const params = new URLSearchParams({ gender, count: String(count) });
      if (search.trim()) params.set("search", search.trim());
      setVoices(await searchVoices(params));
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const add = async (v: VoiceInfo) => {
    try {
      const result = await addVoice(v);
      setAdded((a) => ({ ...a, [v.voice_id]: result.voice_id }));
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const test = async (voiceId: string) => {
    setError(null);
    setTesting(voiceId);
    try {
      const job = await withConfirmation(ask, "Tester la voix", (confirmed) =>
        testVoice({ voice_id: voiceId, text: text || null, confirmed }),
      );
      if (!job) return;
      const done = await finished(job.id);
      const sample = (done.result as { sample?: string } | null)?.sample;
      if (done.status !== "done" || !sample) throw new Error(done.error?.message ?? "Test impossible");
      setSamples((s) => ({ ...s, [voiceId]: voiceSampleUrl(sample) }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setTesting(null);
    }
  };
  const use = async (voiceId: string) => {
    await saveDefaultVoice(voiceId);
    setCurrent(voiceId);
  };

  return (
    <section>
      <header className="page-header">
        <h2>Voix et sons</h2>
      </header>
      {current === DEFAULT_VOICE || !current ? (
        <Notice tone="attention">La voix par défaut (« Adam ») est américaine et sonne plat en français : choisissez une voix française native ci-dessous.</Notice>
      ) : (
        <p className="small">
          Voix utilisée : <code>{current}</code>{" "}
          <Button disabled={testing !== null} onClick={() => test(current)}>
            {testing === current ? "Test en cours…" : "Tester avec mes réglages"}
          </Button>
          {samples[current] ? <audio controls autoPlay src={samples[current]} /> : null}
        </p>
      )}
      <section className="card">
        <div className="row">
          <Field label="Voix">
            <Select value={gender} onChange={(e) => setGender(e.target.value as "male" | "female")}>
              <option value="male">masculines</option>
              <option value="female">féminines</option>
            </Select>
          </Field>
          <Field className="grow" label="Mot-clé">
            <TextInput value={search} placeholder="ex : narration, documentaire, grave" onChange={(e) => setSearch(e.target.value)} />
          </Field>
          <Field label="Nombre">
            <NumberInput min={1} max={50} value={count} onChange={(e) => setCount(Number(e.target.value))} />
          </Field>
          <Button variant="primary" onClick={find}>
            Chercher
          </Button>
        </div>
        <Field label="Texte des tests (facultatif)">
          <TextInput value={text} placeholder="Par défaut : un extrait d'histoire d'environ 200 caractères" onChange={(e) => setText(e.target.value)} />
        </Field>
      </section>
      {error ? <p className="error">{error}</p> : null}
      {voices?.length === 0 ? <EmptyState title={<>Aucune voix trouvée : essayez sans mot-clé.</>} /> : null}
      <div className="voices">
        {voices?.map((v) => {
          const id = added[v.voice_id];
          return (
            <article key={v.voice_id} className="card voice-card">
              <h3>{v.name}</h3>
              <p className="small muted">{[v.accent, v.age, v.descriptive, v.use_case].filter(Boolean).join(", ").replaceAll("_", " ")}</p>
              {v.description ? <p className="small">{v.description}</p> : null}
              {v.free_users_allowed === false ? <p className="small warn">Réservée aux offres payantes</p> : null}
              {v.preview_url ? <audio controls preload="none" src={v.preview_url} /> : null}
              <div className="actions">
                {id ? (
                  <>
                    <Button disabled={testing !== null} onClick={() => test(id)}>
                      {testing === id ? "Test en cours…" : "Tester avec mes réglages"}
                    </Button>
                    <Button variant="primary" disabled={current === id} onClick={() => use(id)}>
                      {current === id ? "Voix utilisée" : "Utiliser cette voix"}
                    </Button>
                  </>
                ) : (
                  <Button onClick={() => add(v)}>Ajouter à mon compte</Button>
                )}
              </div>
              {id && samples[id] ? <audio controls autoPlay src={samples[id]} /> : null}
            </article>
          );
        })}
      </div>
      <MusicSection />
    </section>
  );
}
