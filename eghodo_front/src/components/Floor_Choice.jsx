/** Buttons to pick a floor. One floor needs no choice. */
export default function Floor_Choice({ storeys, value, onChange }) {
  if (storeys.length < 2) return null;
  return (
    <div className="choice" role="group" aria-label="Floor">
      {storeys.map((storey, number) => (
        <button key={storey.name + number} type="button" aria-pressed={number === value} onClick={() => onChange(number)}>
          {storey.name}
        </button>
      ))}
    </div>
  );
}
