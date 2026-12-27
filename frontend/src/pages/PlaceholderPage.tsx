export function PlaceholderPage({ title, milestone }: { title: string; milestone: string }) {
  return (
    <section
      className="lumi-card"
      style={{ padding: 28, textAlign: 'center', maxWidth: 520, margin: '40px auto' }}
    >
      <div style={{ fontSize: 28, marginBottom: 8 }} aria-hidden="true">✦</div>
      <h2 style={{ margin: '0 0 6px', fontSize: 18 }}>{title}</h2>
      <p style={{ margin: 0, color: 'var(--text-2)' }}>
        Scheduled for <strong>{milestone}</strong>. Your backend endpoints for this screen are already ready.
      </p>
    </section>
  );
}
