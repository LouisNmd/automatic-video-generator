/** Caption groups that go by too fast to be read (never blocking). */

/** Caption groups that go by too fast to be read (never blocking): the scene and the words in question. */
export function ReadingWarnings({ lines }: { lines: string[] }) {
  if (!lines.length) return null;
  return (
    <div className="reading-warning small" role="status">
      <strong>Sous-titres trop rapides à lire :</strong>
      <ul>
        {lines.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
    </div>
  );
}
