export function VideoClasses({ classes }: { classes: string[] | null | undefined }) {
  if (!classes?.length) return null;
  return (
    <ul className="video-classes" aria-label="Video classes">
      {classes.map((name) => (
        <li key={name} className="video-classes__chip">{name}</li>
      ))}
    </ul>
  );
}
