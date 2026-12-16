export function ViewSwitch<T extends string>({ label, views, current, onChange }: {
  label: string;
  views: readonly { key: T; label: string }[];
  current: T;
  onChange: (value: T) => void;
}) {
  return <div className="view-switch" role="group" aria-label={label}>
    {views.map(view => (
      <button type="button" key={view.key} aria-pressed={current === view.key} onClick={() => onChange(view.key)}>
        {view.label}
      </button>
    ))}
  </div>;
}
