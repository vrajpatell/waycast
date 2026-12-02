export function Shield({ id, size = 28, muted = false }: { id: string; size?: number; muted?: boolean }) {
  return (
    <span className={`shield${muted ? " shield-muted" : ""}`} style={{ width: size, height: size * 1.07 }} aria-hidden="true">
      <svg viewBox="0 0 30 32">
        <path d="M3 4 Q15 0 27 4 Q29 18 15 31 Q1 18 3 4Z" />
      </svg>
      <span style={{ fontSize: size * 0.5 }}>{id}</span>
    </span>
  );
}
