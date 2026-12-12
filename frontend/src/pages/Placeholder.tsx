export function Placeholder({ title, milestone, items }: { title: string; milestone: string; items: string[] }) {
  return (
    <section>
      <h1 className="page-title">{title}</h1>
      <div className="card not-built">
        <span className="tag">Not built yet · {milestone}</span>
        <p>This section is a navigation placeholder. Nothing here is mocked: it will be built
           against real data in {milestone}.</p>
        <h3>Planned</h3>
        <ul>{items.map((i) => <li key={i}>{i}</li>)}</ul>
      </div>
    </section>
  );
}
